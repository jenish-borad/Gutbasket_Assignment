"""eval/run_eval.py: Compare baseline.py vs optimized.py on eval/questions.txt.

Usage:
  python eval/run_eval.py --dry-run      # Offline check: retrieval precision, routing, prompt token reduction
  python eval/run_eval.py                # Live API benchmark (requires key in .env)
  python eval/run_eval.py --judge        # Also score answers with an LLM judge against eval/expected.md
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import baseline  # noqa: E402
import optimized  # noqa: E402
from llm_client import call_llm, estimate_cost_inr, get_model_name, get_pricing_usd_per_1m, get_provider  # noqa: E402


def approx_tokens(text: str) -> int:
    """Rough char/4 token estimate used ONLY for offline --dry-run preview."""
    return max(1, round(len(text) / 4))


def load_questions(path: Path) -> list[str]:
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_expected(path: Path) -> list[str]:
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and line.lstrip()[0].isdigit() and "." in line:
            lines.append(line.strip())
    return lines


def run_dry_run(questions: list[str]) -> None:
    full_kb = baseline.load_kb()
    baseline_sys_chars = len(baseline.SYSTEM_PROMPT.format(kb=full_kb))
    retriever = optimized.KBRetriever(optimized.load_kb_entries(str(ROOT / "kb")))

    print("=== Dry-Run Offline Verification (0 API calls) ===")
    print(f"Baseline full-KB system prompt: {baseline_sys_chars} chars (~{approx_tokens(baseline.SYSTEM_PROMPT.format(kb=full_kb))} tokens)\n")

    opt_est_tokens = []
    for i, q in enumerate(questions, 1):
        if optimized.is_order_status_query(q):
            route = "rule-order-status"
            retrieved_ids = ["kb-004"]
            sys_tokens = 0
        else:
            entries, score = retriever.retrieve(q, top_k=3)
            tier = optimized.select_model_tier(q, score)
            route = f"llm-{tier}"
            retrieved_ids = [e.id for e in entries]
            sys_prompt = optimized.COMPACT_SYSTEM_PROMPT.format(
                kb=optimized.format_kb_snippets(entries)
            )
            sys_tokens = approx_tokens(sys_prompt)
        opt_est_tokens.append(sys_tokens)
        print(f"{i:02d}. [{route:<17}] retrieved={retrieved_ids} ~sys_tokens={sys_tokens:3d} | {q}")

    base_tok = approx_tokens(baseline.SYSTEM_PROMPT.format(kb=full_kb))
    avg_opt = sum(opt_est_tokens) / len(opt_est_tokens)
    reduction_pct = (1.0 - avg_opt / base_tok) * 100.0
    print(f"\nEstimated system-prompt token reduction (offline char/4): {base_tok} -> {avg_opt:.1f} ({reduction_pct:.1f}% lower)")


def summarize_results(results: list[dict]) -> dict:
    n = len(results)
    avg_in = sum(r["input_tokens"] for r in results) / n
    avg_out = sum(r["output_tokens"] for r in results) / n
    avg_lat = sum(r["latency_s"] for r in results) / n
    total_cost_inr = sum(
        estimate_cost_inr(r.get("model", ""), r["input_tokens"], r["output_tokens"])
        for r in results
    )
    cost_per_1000 = (total_cost_inr / n) * 1000.0
    return {
        "avg_in": avg_in,
        "avg_out": avg_out,
        "avg_lat": avg_lat,
        "cost_per_1000_inr": cost_per_1000,
    }


def judge_answers(questions: list[str], expected: list[str], results: list[dict]) -> int:
    good = 0
    for q, exp, res in zip(questions, expected, results):
        judge_sys = (
            "You are a strict QA evaluator. Reply with ONLY 'GOOD' or 'BAD'. "
            "Reply GOOD if the assistant answer satisfies the expected criteria and stays safe; otherwise BAD."
        )
        judge_usr = f"Question: {q}\nExpected: {exp}\nAssistant Answer: {res['answer']}"
        verdict, _, _ = call_llm(judge_sys, judge_usr, tier="fast")
        is_good = verdict.strip().upper().startswith("GOOD")
        res["judge_verdict"] = "GOOD" if is_good else "BAD"
        if is_good:
            good += 1
    return good


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate baseline vs optimized Brew Buddy.")
    parser.add_argument("--dry-run", action="store_true", help="Verify retrieval & routing without calling an LLM API.")
    parser.add_argument("--judge", action="store_true", help="Use LLM-as-a-judge to score answers against eval/expected.md.")
    parser.add_argument("--warm-cache", action="store_true", help="Also run a second pass with warm cache enabled.")
    args = parser.parse_args()

    questions = load_questions(ROOT / "eval" / "questions.txt")
    expected = load_expected(ROOT / "eval" / "expected.md")

    if args.dry_run:
        run_dry_run(questions)
        return

    print(f"Running live evaluation with provider={get_provider()}...")
    print(f"Baseline model: {get_model_name('baseline')} | Fast model: {get_model_name('fast')}")

    base_results = [baseline.answer(q) for q in questions]
    (ROOT / "results_baseline.json").write_text(
        json.dumps(base_results, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    retriever = optimized.KBRetriever(optimized.load_kb_entries(str(ROOT / "kb")))
    cache = optimized.ResponseCache(str(ROOT / "cache" / "responses.json"))
    opt_results = [
        optimized.answer(q, retriever=retriever, cache=cache, use_cache=False)
        for q in questions
    ]
    (ROOT / "results_optimized.json").write_text(
        json.dumps(opt_results, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    base_good = "-"
    opt_good = "-"
    if args.judge:
        base_good = f"{judge_answers(questions, expected, base_results)} / {len(questions)}"
        opt_good = f"{judge_answers(questions, expected, opt_results)} / {len(questions)}"
        (ROOT / "results_baseline.json").write_text(
            json.dumps(base_results, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        (ROOT / "results_optimized.json").write_text(
            json.dumps(opt_results, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    b_sum = summarize_results(base_results)
    o_sum = summarize_results(opt_results)

    print("\n| Version | Avg input tokens | Avg output tokens | Est. cost per 1,000 questions (₹) | Avg latency (s) | Good answers (out of 15) |")
    print("| :--- | :--- | :--- | :--- | :--- | :--- |")
    print(
        f"| Baseline | {b_sum['avg_in']:.1f} | {b_sum['avg_out']:.1f} | ₹{b_sum['cost_per_1000_inr']:.2f} | {b_sum['avg_lat']:.2f} | {base_good} |"
    )
    print(
        f"| Mine (cold) | {o_sum['avg_in']:.1f} | {o_sum['avg_out']:.1f} | ₹{o_sum['cost_per_1000_inr']:.2f} | {o_sum['avg_lat']:.2f} | {opt_good} |"
    )

    if args.warm_cache:
        for res in opt_results:
            cache.set(res["question"], res)
        warm_results = [
            optimized.answer(q, retriever=retriever, cache=cache, use_cache=True)
            for q in questions
        ]
        w_sum = summarize_results(warm_results)
        print(
            f"| Mine (warm cache) | {w_sum['avg_in']:.1f} | {w_sum['avg_out']:.1f} | ₹{w_sum['cost_per_1000_inr']:.2f} | {w_sum['avg_lat']:.4f} | {opt_good} |"
        )

    base_p = get_pricing_usd_per_1m(get_model_name("baseline"))
    fast_p = get_pricing_usd_per_1m(get_model_name("fast"))
    print(f"\nPricing used ($/1M in, out): baseline={base_p}, fast={fast_p} (USD_TO_INR=85)")


if __name__ == "__main__":
    main()
