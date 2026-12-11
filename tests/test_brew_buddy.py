"""Tests for Part B: Brew Buddy retrieval, routing, caching, and baseline contract."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import baseline
import optimized


def test_kb_has_seed_and_expanded_entries():
    entries = optimized.load_kb_entries(str(ROOT / "kb"))
    ids = {e.id for e in entries}
    assert len(entries) >= 15
    for seed_id in ("kb-001", "kb-002", "kb-003", "kb-004", "kb-005"):
        assert seed_id in ids


def test_bm25_retrieval_accuracy_and_hinglish():
    retriever = optimized.KBRetriever(optimized.load_kb_entries(str(ROOT / "kb")))

    brewing, _ = retriever.retrieve("How do I make cold brew at home?", top_k=3)
    assert brewing[0].id == "kb-002"

    hinglish, _ = retriever.retrieve("cold brew kitne din chalega?", top_k=3)
    assert any(e.id == "kb-001" for e in hinglish)

    pregnancy, _ = retriever.retrieve("Is it okay to drink coffee during pregnancy?", top_k=3)
    assert pregnancy[0].id == "kb-003"

    offer, _ = retriever.retrieve("Is there any discount code or offer running right now?", top_k=3)
    assert offer[0].id == "kb-012"

    off_topic, score = retriever.retrieve("Who won the IPL?", top_k=3)
    assert off_topic == []
    assert score == 0.0


def test_order_status_fast_path_precision():
    assert optimized.is_order_status_query("My order hasn't arrived.") is True
    assert optimized.is_order_status_query("mera order abhi tak nahi aaya bhai, kab milega?") is True
    assert optimized.is_order_status_query("Where is my order DB10231?") is True

    # Must NOT swallow damaged/refund/cancellation questions
    assert optimized.is_order_status_query("Your cold brew arrived warm and leaking, refund please!") is False
    assert optimized.is_order_status_query("Can I cancel my order after placing it?") is False


def test_model_routing_and_caching(tmp_path):
    retriever = optimized.KBRetriever(optimized.load_kb_entries(str(ROOT / "kb")))
    cache = optimized.ResponseCache(str(tmp_path / "cache.json"))

    calls = []

    def fake_llm(sys_p: str, usr_p: str, tier: str):
        calls.append((tier, len(sys_p)))
        return (f"Mocked reply ({tier})", 250, 40)

    # 1. Order status skips LLM completely
    res_order = optimized.answer(
        "My order hasn't arrived.",
        retriever=retriever,
        cache=cache,
        use_cache=True,
        llm_fn=fake_llm,
    )
    assert res_order["route"] == "rule-order-status"
    assert res_order["input_tokens"] == 0
    assert len(calls) == 0

    # 2. Normal KB question routes to fast model, then punctuation variant hits cache
    res1 = optimized.answer(
        "How do I make cold brew at home?",
        retriever=retriever,
        cache=cache,
        use_cache=True,
        llm_fn=fake_llm,
    )
    assert res1["route"] == "llm-fast"
    assert len(calls) == 1

    res2 = optimized.answer(
        "  how do i make cold brew at home  ",
        retriever=retriever,
        cache=cache,
        use_cache=True,
        llm_fn=fake_llm,
    )
    assert res2["route"] == "cache"
    assert res2["input_tokens"] == 0
    assert len(calls) == 1

    # 3. Angry damaged complaint escalates to baseline model
    res_angry = optimized.answer(
        "Your cold brew arrived warm and leaking, this is ridiculous!",
        retriever=retriever,
        cache=cache,
        use_cache=True,
        llm_fn=fake_llm,
    )
    assert res_angry["route"] == "llm-baseline"
    assert len(calls) == 2


def test_baseline_contract_with_mocked_llm(monkeypatch):
    kb_text = baseline.load_kb()
    assert "kb-001" in kb_text
    assert "kb-017" in kb_text

    monkeypatch.setattr(baseline, "call_llm", lambda sys_p, usr_p: ("Mock baseline", 1050, 50))
    out = baseline.answer("How do I make cold brew at home?")
    assert out["answer"] == "Mock baseline"
    assert out["input_tokens"] == 1050
    assert out["output_tokens"] == 50
