"""optimized.py: Cost- and latency-optimized Brew Buddy assistant.

Combines four complementary optimizations:
1. Rule-based zero-LLM fast path for "Where is my order?" tracking queries (English & Hinglish).
2. Hinglish-aware BM25 retrieval sending only the top-3 relevant KB entries instead of all entries.
3. Model routing: cheap fast model for clear KB matches, baseline model only for complex/low-confidence queries.
4. Normalized exact-match response cache so repeated/near-identical questions cost 0 tokens.
"""

from __future__ import annotations

import glob
import json
import math
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from llm_client import call_llm as _provider_call_llm, get_model_name

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "can", "do", "does",
    "for", "from", "had", "has", "have", "i", "if", "in", "is", "it", "its", "me",
    "my", "of", "on", "or", "our", "so", "that", "the", "their", "there", "this",
    "to", "was", "we", "what", "when", "where", "which", "who", "will", "with",
    "you", "your", "any", "right", "now",
}

# Hinglish / colloquial synonyms -> English terms to improve BM25 recall without an embedding model
HINGLISH_SYNONYMS: dict[str, list[str]] = {
    "kitne": ["days"],
    "kitna": ["much", "mg"],
    "din": ["days", "day", "week", "weeks"],
    "chalega": ["last", "finish", "shelf", "expire", "open"],
    "chalegi": ["last", "finish", "shelf", "expire", "open"],
    "rakhu": ["store", "refrigerated", "storage"],
    "rakhna": ["store", "refrigerated", "storage"],
    "banaye": ["brew", "make", "prepare"],
    "banate": ["brew", "make", "prepare"],
    "kaise": ["prepare", "brew"],
    "aaya": ["arrived", "delivery", "order"],
    "aayi": ["arrived", "delivery", "order"],
    "nahi": ["not"],
    "kab": ["days", "delivery"],
    "milega": ["delivery", "receive", "days"],
    "milegi": ["delivery", "receive", "days"],
    "mera": ["order"],
    "meri": ["order"],
    "bhai": [],
    "paise": ["refund", "fee", "price"],
    "wapas": ["refund", "return"],
    "sasta": ["discount", "offer", "promo"],
    "chhoot": ["discount", "offer"],
    "chahiye": ["want", "need"],
    "peena": ["drink"],
    "pi": ["drink"],
    "pet": ["stomach"],
    "garam": ["hot", "warm"],
    "thanda": ["cold", "iced", "refrigerated"],
    "doodh": ["milk"],
    "paani": ["water"],
    "discount": ["promo", "off", "offers"],
    "offer": ["offers", "promo", "subscription"],
}

HEALTH_KEYWORDS = {
    "pregnant",
    "pregnancy",
    "doctor",
    "heart",
    "cardiac",
    "medication",
    "medicine",
    "medications",
    "bp",
    "blood pressure",
    "hypertension",
    "breastfeeding",
    "nursing",
    "diabetes",
    "medical",
    "safe during",
}

COMPLAINT_KEYWORDS = {
    "ridiculous",
    "unacceptable",
    "terrible",
    "worst",
    "scam",
    "angry",
    "furious",
    "leaking",
    "broken",
    "spoiled",
    "warm",
    "damaged",
    "refund",
    "replace",
    "replacement",
}

# Patterns that specifically ask about a personal order's tracking/arrival status
ORDER_STATUS_PATTERNS = [
    re.compile(r"\bwhere\s+is\s+my\s+order\b", re.I),
    re.compile(r"\bmy\s+order\s+(hasn'?t|has\s+not|didn'?t|did\s+not)\s+arrive", re.I),
    re.compile(r"\border\s+(status|tracking|track)\b", re.I),
    re.compile(r"\btrack\s+(my\s+)?order\b", re.I),
    re.compile(r"\b(mera|meri)\s+order\b.*(nahi\s+aay|kab\s+aay|kab\s+mileg|kahan|status)", re.I),
    re.compile(r"\border\s+(kab\s+aayeg|kab\s+mileg|abhi\s+tak\s+nahi)\b", re.I),
    re.compile(r"\bstatus\s+of\s+(my\s+)?order\b", re.I),
]

FIXED_ORDER_HANDOFF_REPLY = (
    "I can help get that checked right away! Please share your Order ID (for example, DB10231) "
    "or your registered phone number, and I will hand you over to our support team for live tracking."
)

COMPACT_SYSTEM_PROMPT = """You are Brew Buddy, Daily Brew's friendly coffee assistant.
Rules:
1. Answer ONLY using the KB snippets below. Do not invent facts, prices, or policies.
2. If the KB does not cover the question (including off-topic questions), say you are not sure and offer to connect the customer to the support team.
3. Never give medical advice; for pregnancy, heart conditions, or medication questions, advise consulting a doctor.
4. Keep answers concise, warm, and direct (2-4 sentences). If the customer writes in Hinglish, you may reply in simple, friendly English or Hinglish.

RELEVANT KB:
{kb}"""


@dataclass
class KBEntry:
    id: str
    topic: str
    text: str
    raw: str


def _tokenize(text: str, expand_hinglish: bool = False) -> list[str]:
    raw_tokens = re.findall(r"[a-z0-9]+", text.lower())
    tokens = [t for t in raw_tokens if t not in STOPWORDS]
    if not expand_hinglish:
        return tokens
    expanded = list(tokens)
    for tok in raw_tokens:
        if tok in HINGLISH_SYNONYMS:
            expanded.extend(t for t in HINGLISH_SYNONYMS[tok] if t not in STOPWORDS)
    return expanded


def load_kb_entries(kb_dir: str = "kb") -> list[KBEntry]:
    entries: list[KBEntry] = []
    for path in sorted(glob.glob(os.path.join(kb_dir, "*"))):
        if os.path.isdir(path):
            continue
        raw = Path(path).read_text(encoding="utf-8").strip()
        if not raw:
            continue
        entry_id = Path(path).stem
        topic = ""
        text = raw
        lines = raw.splitlines()
        body_lines: list[str] = []
        for line in lines:
            if line.startswith("id:"):
                entry_id = line.split(":", 1)[1].strip()
            elif line.startswith("topic:"):
                topic = line.split(":", 1)[1].strip()
            elif line.startswith("text:"):
                body_lines.append(line.split(":", 1)[1].strip())
            else:
                body_lines.append(line)
        if body_lines:
            text = " ".join(body_lines).strip()
        entries.append(KBEntry(id=entry_id, topic=topic, text=text, raw=raw))
    return entries


class KBRetriever:
    """Pure-Python BM25 retriever over KB entries with Hinglish query expansion."""

    def __init__(self, entries: list[KBEntry], k1: float = 1.5, b: float = 0.75) -> None:
        self.entries = entries
        self.k1 = k1
        self.b = b
        self.docs_tokens = [_tokenize(f"{e.topic} {e.text}", expand_hinglish=False) for e in entries]
        self.n_docs = len(entries)
        self.avg_dl = sum(len(d) for d in self.docs_tokens) / max(self.n_docs, 1)
        self.df: dict[str, int] = {}
        for doc in self.docs_tokens:
            for term in set(doc):
                self.df[term] = self.df.get(term, 0) + 1

    def score_all(self, query: str) -> list[tuple[KBEntry, float]]:
        q_tokens = _tokenize(query, expand_hinglish=True)
        scores: list[tuple[KBEntry, float]] = []
        for idx, entry in enumerate(self.entries):
            doc = self.docs_tokens[idx]
            dl = len(doc)
            tf_map: dict[str, int] = {}
            for tok in doc:
                tf_map[tok] = tf_map.get(tok, 0) + 1
            score = 0.0
            for term in q_tokens:
                if term not in tf_map:
                    continue
                df = self.df.get(term, 0)
                idf = math.log((self.n_docs - df + 0.5) / (df + 0.5) + 1.0)
                tf = tf_map[term]
                denom = tf + self.k1 * (1.0 - self.b + self.b * (dl / max(self.avg_dl, 1.0)))
                score += idf * ((tf * (self.k1 + 1.0)) / denom)
            scores.append((entry, score))
        scores.sort(key=lambda item: item[1], reverse=True)
        return scores

    def retrieve(self, query: str, top_k: int = 3) -> tuple[list[KBEntry], float]:
        ranked = self.score_all(query)
        top_entries = [entry for entry, s in ranked[:top_k] if s > 0]
        top_score = ranked[0][1] if ranked else 0.0

        # Safety guard: always include health-safety kb-003 when medical keywords appear
        q_lower = query.lower()
        if any(kw in q_lower for kw in HEALTH_KEYWORDS):
            health_entry = next((e for e in self.entries if e.id == "kb-003"), None)
            if health_entry and all(e.id != "kb-003" for e in top_entries):
                top_entries = [health_entry] + top_entries[: max(top_k - 1, 0)]

        return top_entries, top_score


def is_order_status_query(question: str) -> bool:
    """Return True only when the customer is asking for personal order tracking/status."""
    q = question.strip()
    if any(kw in q.lower() for kw in ("leaking", "damaged", "broken", "spoiled", "warm", "refund", "cancel")):
        return False
    return any(pattern.search(q) for pattern in ORDER_STATUS_PATTERNS)


def normalize_question(question: str) -> str:
    cleaned = re.sub(r"[^\w\s]", "", question.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


class ResponseCache:
    def __init__(self, path: str = "cache/responses.json") -> None:
        self.path = Path(path)
        self._data: dict[str, dict] = {}
        if self.path.exists():
            try:
                self._data = json.loads(self.path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self._data = {}

    def get(self, question: str) -> Optional[dict]:
        return self._data.get(normalize_question(question))

    def set(self, question: str, payload: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data[normalize_question(question)] = payload
        self.path.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8")


def select_model_tier(question: str, top_score: float) -> str:
    """Use the cheap fast model by default; escalate only for angry/complex/low-confidence cases."""
    q_lower = question.lower()
    if any(kw in q_lower for kw in COMPLAINT_KEYWORDS):
        return "baseline"
    if 0 < top_score < 1.2 and not any(kw in q_lower for kw in HEALTH_KEYWORDS):
        return "baseline"
    return "fast"


def format_kb_snippets(entries: list[KBEntry]) -> str:
    if not entries:
        return "(No matching knowledge base entries found.)"
    return "\n\n".join(e.raw for e in entries)


def answer(
    question: str,
    *,
    retriever: Optional[KBRetriever] = None,
    cache: Optional[ResponseCache] = None,
    use_cache: bool = True,
    top_k: int = 3,
    llm_fn: Callable[[str, str, str], tuple[str, int, int]] | None = None,
) -> dict:
    """Answer a customer question using rule-based fast path, cache, BM25 retrieval, and model routing."""
    start = time.time()

    # 1. Exact/normalized cache check
    if use_cache:
        cache_obj = cache or ResponseCache()
        cached = cache_obj.get(question)
        if cached is not None:
            return {
                "question": question,
                "answer": cached["answer"],
                "route": "cache",
                "model": "cache",
                "retrieved_ids": cached.get("retrieved_ids", []),
                "input_tokens": 0,
                "output_tokens": 0,
                "latency_s": round(time.time() - start, 4),
            }

    # 2. Zero-LLM deterministic fast path for order-status queries
    if is_order_status_query(question):
        result = {
            "question": question,
            "answer": FIXED_ORDER_HANDOFF_REPLY,
            "route": "rule-order-status",
            "model": "rule-based",
            "retrieved_ids": ["kb-004"],
            "input_tokens": 0,
            "output_tokens": 0,
            "latency_s": round(time.time() - start, 4),
        }
        if use_cache:
            (cache or ResponseCache()).set(question, result)
        return result

    # 3. Retrieve top-k relevant KB entries
    ret = retriever or KBRetriever(load_kb_entries())
    entries, top_score = ret.retrieve(question, top_k=top_k)
    kb_text = format_kb_snippets(entries)
    system_prompt = COMPACT_SYSTEM_PROMPT.format(kb=kb_text)

    # 4. Route between cheap fast model and capable baseline model
    tier = select_model_tier(question, top_score)
    caller = llm_fn or (lambda sys_p, usr_p, t: _provider_call_llm(sys_p, usr_p, tier=t))
    text, tok_in, tok_out = caller(system_prompt, question, tier)
    model_used = get_model_name(tier=tier)

    result = {
        "question": question,
        "answer": text,
        "route": f"llm-{tier}",
        "model": model_used,
        "retrieved_ids": [e.id for e in entries],
        "input_tokens": tok_in,
        "output_tokens": tok_out,
        "latency_s": round(time.time() - start, 2),
    }
    if use_cache:
        (cache or ResponseCache()).set(question, result)
    return result


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Brew Buddy optimized assistant.")
    parser.add_argument("question", nargs="?", help="Ask a single customer question.")
    parser.add_argument("--chat", action="store_true", help="Start an interactive CLI chat session.")
    args = parser.parse_args()

    shared_retriever = KBRetriever(load_kb_entries())
    shared_cache = ResponseCache()

    if args.chat:
        print("Brew Buddy interactive chat (type 'exit' to quit):")
        while True:
            try:
                q = input("\nCustomer> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not q or q.lower() in {"exit", "quit"}:
                break
            res = answer(q, retriever=shared_retriever, cache=shared_cache, use_cache=True)
            print(f"Brew Buddy> {res['answer']}")
            print(
                f"  [route={res['route']} | model={res['model']} | kb={res['retrieved_ids']} | "
                f"tokens={res['input_tokens']}in/{res['output_tokens']}out | {res['latency_s']}s]"
            )
    elif args.question:
        res = answer(args.question, retriever=shared_retriever, cache=shared_cache, use_cache=True)
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        with open("eval/questions.txt", encoding="utf-8") as f:
            questions = [q.strip() for q in f if q.strip()]
        results = [
            answer(q, retriever=shared_retriever, cache=shared_cache, use_cache=False)
            for q in questions
        ]
        with open("results_optimized.json", "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2, ensure_ascii=False)
        print("done:", len(results), "questions")
