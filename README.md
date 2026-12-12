# Daily Brew — Brew Buddy Optimization (Part B) & WISMO Support Tool (Part C)

A complete solution for the Daily Brew take-home assignment covering:
- **Live Demo (Render):** https://gutbasket-assignment.onrender.com/
- **Part B (Mandatory):** Cost- and latency-optimized "Brew Buddy" AI assistant (`baseline.py`, `optimized.py`, `/kb`, `/eval`, multi-provider LLM client, and Dubai multi-market config).
- **Part C (Internal Tool):** "Where is my order?" (WISMO) internal support console backed by SQLite with B-tree indexes, 1,000 generated orders, 50 tickets, editable status-aware replies, and SLA/repeat-ticket flags.

---

## Run It in Under 5 Minutes

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Verify everything offline (no API key required)
```bash
# Run unit & integration tests (10 tests)
pytest -v

# Check Brew Buddy retrieval, Hinglish expansion, order-status bypass & prompt token reduction
python eval/run_eval.py --dry-run
```

### 3. Run Part C — "Where is my order?" Support Web App
```bash
# (Optional) Regenerate data/orders.csv (1,000 rows) & data/tickets.csv (50 rows)
python scripts/generate_data.py

# Start the Flask + SQLite support console (includes the Brew Buddy AI Chat tab)
python -m support_tool.app
```
Open **http://127.0.0.1:5000** in your browser.
- Try searching `9876500011` (Asha R), `DB10231`, `DL883355`, or `DB10232`.
- Filter Open Tickets by **Shipped >7d**, **>1 Open Ticket**, or **Resolved**, edit any suggested reply, and click **Send & Resolve**.
- Click the **Brew Buddy AI Chat** tab to ask Brew Buddy questions live in the browser (or run `python optimized.py --chat` in the terminal).

### 4. Run Part B Live Benchmark (Baseline vs. Optimized)
```bash
# Copy .env.example to .env and add an API key (Gemini, Groq, OpenAI, or Anthropic)
copy .env.example .env

# Run baseline vs optimized on all 15 questions (with optional --judge and --warm-cache)
python eval/run_eval.py --judge --warm-cache
```

---

## Part B: Making "Brew Buddy" Cheaper and Better

### What Changed (`optimized.py` vs. `baseline.py`)
1. **Skip LLM for Order-Status Queries (`rule-order-status`):** Regexes covering both English (`My order hasn't arrived`, `Where is my order`) and Hinglish (`mera order abhi tak nahi aaya bhai, kab milega?`) return a fixed handover reply asking for the Order ID / phone number — **0 tokens, <1 ms**. Damaged/refund/cancel messages are explicitly excluded so they still get empathetic policy handling.
2. **Hinglish-Aware BM25 Top-3 Retrieval:** Instead of pasting all 17 KB files into every prompt (~1,060 est. tokens), pure-Python BM25 with stopword filtering and Hinglish query expansion sends only the top 3 matching entries (plus a medical safety guard forcing `kb-003` whenever pregnancy/heart/medication terms appear).
3. **Model Routing (`fast` vs. `baseline`):** Straightforward KB questions route to the provider's small, cheap model (`gemini-2.5-flash-lite`, `llama-3.1-8b-instant`, `gpt-4o-mini`, or `claude-haiku-4-5`); angry/damaged complaints or low-confidence matches escalate to the larger `baseline` model.
4. **Normalized Response Cache (`cache/responses.json`):** Punctuation/case-normalized caching answers repeated or near-identical questions in <1 ms at **0 tokens**.

### Measured Offline Verification (`python eval/run_eval.py --dry-run`)
- **System prompt size reduction:** ~1,060 est. tokens (full 17-entry KB) → **256.3 est. tokens** average (**75.8% reduction**), using `chars / 4` approximation before live API tokenization.
- **Zero-LLM fast path:** 2 / 15 questions (`My order hasn't arrived.`, `mera order abhi tak nahi aaya bhai, kab milega?`) handled at 0 tokens.
- **Retrieval & safety accuracy:** 15 / 15 expected KB/routing matches (medical questions retrieve `kb-003`, off-topic `Who won the IPL?` retrieves `[]`, Hinglish `cold brew kitne din chalega?` retrieves `kb-001` & `kb-006`).

### Live Benchmark Results Table (Step 5)
Measured live against Gemini (`baseline` = `gemini-2.5-flash`, `fast` = `gemini-flash-lite-latest`, `USD_TO_INR = 85`, scored by manual review + `--judge` against [`eval/expected.md`](eval/expected.md)):

| Version | Avg input tokens | Avg output tokens | Est. cost per 1,000 questions (₹) | Avg latency (s) | Good answers (out of 15) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Baseline (`gemini-2.5-flash`) | 1189.3 | 38.7 | ₹38.56 | 3.98 | 15 / 15 |
| Mine (cold) | 276.7 | 32.5 | ₹4.35 | 3.43 | 15 / 15 |
| Mine (warm cache) | 0.0 | 0.0 | ₹0.00 | 0.0000 | 15 / 15 |

- **Input token reduction:** **76.7%** (`1189.3 -> 276.7` avg tokens on cold run)
- **Cost reduction per 1,000 questions:** **88.7% cheaper** (`₹38.56 -> ₹4.35` on cold run, `₹0.00` on warm cache) without losing any quality (**15 / 15** good answers)

**Cost Formula (used by `eval/run_eval.py`):**
$$\text{Cost per 1,000 questions (₹)} = \frac{1000}{N} \sum_{i=1}^{N} \left(\frac{\text{in\_tokens}_i}{10^6} \cdot P_{\text{in}} + \frac{\text{out\_tokens}_i}{10^6} \cdot P_{\text{out}}\right) \times 85$$
where $P_{\text{in}}, P_{\text{out}}$ are USD per 1M tokens: `gemini-2.5-flash` = `($0.30, $2.50)` and `gemini-flash-lite-latest` = `($0.10, $0.40)`.

### Part B Bonus: Supporting Dubai (Multi-Country Without Copy-Pasting)
See [`config/markets.json`](config/markets.json). Rather than duplicating prompts or retrieval code:
1. **Shared vs. Market KB overlays:** Store universal coffee knowledge (`kb-001` brewing, `kb-003` medical safety, `kb-005` caffeine) in `kb/shared/` and load market-specific files (`kb/in/` vs. `kb/ae/`) dynamically from `markets[country].kb_dirs`.
2. **Parameterized facts:** Prices (`INR ₹` vs. `AED`), dispatch/delivery SLAs, COD fees, and support hours live in `config/markets.json` and are injected as template variables into the prompt/replies.
3. **Language rule:** Setting `"languages": ["en", "ar"]` and a 1-line locale instruction lets the same model and BM25 pipeline (with an Arabic synonym map alongside the Hinglish one) serve Dubai customers without maintaining a second codebase.

---

## Part C: "Where Is My Order?" Support Tool

### Features Implemented
- **1,000-row realistic dataset** ([`data/orders.csv`](data/orders.csv)) & **50 tickets** ([`data/tickets.csv`](data/tickets.csv)) preserving the exact seed rows `DB10231`–`DB10234` and `T501`–`T502`.
- **SQLite (`data/support.db`) + Web UI** (`support_tool/app.py`):
  - **Search** by phone number, Order ID, or AWB; displays all matching customer orders **newest first**.
  - **Open Tickets Queue** showing each customer's latest order, status-specific **editable suggested reply** (`packed`, `shipped`, delayed `shipped`, `delivered`, `returned`), and persistence on **Send & Resolve** / **Save Draft**.
  - **Proactive Flags:** Highlights orders **shipped > 7 days ago and still not delivered** and **customers with > 1 open ticket**, with one-click filter views.

### Question 5: Would Search Still Be Fast at 1 Lakh (100,000) Orders?
**Yes — with proper B-tree indexes and index-friendly SQL.**
Scanning a CSV file at 100,000 rows is $O(N)$ per search. In SQLite, we created B-tree indexes ($O(\log N)$ lookup):
- `PRIMARY KEY` index on `orders(order_id)`
- `idx_orders_awb` on `orders(awb)`
- Composite covering index `idx_orders_phone_created` on `orders(customer_phone, created_at DESC)` (avoids sorting all orders per customer at query time)
- `idx_tickets_phone_status` on `tickets(customer_phone, status)`

We benchmarked `search_customer_orders()` on **100,000 rows** in SQLite:
- Before fixing `UPPER(...)` + `OR` (which forced a full-table scan): **56.25–58.03 ms**.
- After rewriting as a `UNION` of three direct B-tree index seeks: **0.44 ms** (by Order ID), **0.15 ms** (by AWB), and **0.14 ms** (by Phone).

---

## What I'd Do Next With Another Week
1. **Run & track multi-provider evals:** Benchmark Gemini Flash-Lite vs. Groq Llama-3.1-8B on `eval/questions.txt` plus a 50-question Hinglish/edge-case test set, and log weekly regressions in CI.
2. **Fuzzy/semantic caching & typo tolerance:** Add character n-gram or lightweight embedding similarity for near-duplicate cache hits and misspelled queries (`coffe`, `delivry`).
3. **Live courier webhook sync + Brew Buddy → WISMO handoff:** Connect Brew Buddy's order-status fast path directly to the Part C SQLite lookup (after OTP/phone verification) so customers get instant AWB tracking without needing a human agent at all.
4. **Role-based auth & audit log:** Add agent login, reply templates configurable from JSON, and CSV/webhook export for resolved support tickets.
