# Project Instructions for AI Coding Assistants

## Project Overview
This repository implements the Daily Brew take-home assignment:
- **Part B (Mandatory)**: "Brew Buddy" AI customer assistant optimization (`baseline.py`, `optimized.py`, `kb/`, `eval/`).
- **Part C (Internal Tool)**: "Where is my order?" support tool backed by SQLite + Flask (`support_tool/`, `data/`, `scripts/generate_data.py`).

## Repository Structure
- `kb/` — Knowledge base files (`kb-001.txt` .. `kb-017.txt`). Keep exact `id:`, `topic:`, `text:` format so `baseline.py`'s `load_kb()` and `optimized.py`'s BM25 retriever both parse them cleanly.
- `llm_client.py` — Unified HTTP client supporting Gemini, Groq, OpenAI, Anthropic, and OpenAI-compatible endpoints via `.env`.
- `baseline.py` — Starter naive Brew Buddy implementation (sends full KB every request). Do not break its CLI or output format (`results_baseline.json`).
- `optimized.py` — Optimized Brew Buddy pipeline (rule-based order-status fast path, Hinglish-aware BM25 top-k retrieval, exact/normalized response cache, and model routing).
- `eval/` — `questions.txt`, `expected.md`, and `run_eval.py` for honest baseline vs. optimized benchmarking.
- `config/markets.json` — Multi-region configuration (India INR + Dubai AED bonus).
- `scripts/generate_data.py` — Generates ~1,000 realistic orders and ~50 tickets starting from the assignment's exact seed rows.
- `support_tool/` — SQLite indexer (`db.py`), reply engine (`replies.py`), and Flask web app (`app.py`, `templates/`, `static/`).
- `tests/` — Pytest unit and integration tests for retrieval, routing, caching, SQLite search, flags, and API endpoints.

## Commands
- Install deps: `pip install -r requirements.txt`
- Run dry-run check (no API key needed): `python eval/run_eval.py --dry-run`
- Run live Brew Buddy eval (requires key in `.env`): `python eval/run_eval.py`
- Generate 1,000-row dataset: `python scripts/generate_data.py`
- Start Support Tool web app: `python -m support_tool.app` (opens on `http://127.0.0.1:5000`)
- Run tests: `pytest -v`

## Engineering Rules & What NOT to Do
1. **Never fabricate metrics or test results.** Only report token counts, latencies, and scores measured from real runs.
2. **Never commit secrets or `.env`.** Only read API keys from environment variables / `.env`.
3. **Preserve `baseline.py` contract.** Keep `load_kb()`, `SYSTEM_PROMPT`, `call_llm(system, user)`, and `answer(question)` intact.
4. **Medical safety:** Never generate medical advice; always direct pregnancy, heart condition, or medication questions to a doctor (`kb-003`).
5. **Preserve seed data:** `data/orders.csv` must keep `DB10231`–`DB10234` and `data/tickets.csv` must keep `T501`–`T502` verbatim.
6. **Keep code modular and tested:** Write unit tests for any new business logic (retrieval, routing, 7-day delay flag, multi-ticket flag, search indexes).
