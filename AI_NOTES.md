# AI Notes — Where AI Needed Correction & Key Decisions

## 3 Places Where the AI Got Something Wrong or Sub-Optimal (and How It Was Fixed)

### 1. BM25 Retriever Poisoned by English Stopwords (`optimized.py`)
- **What went wrong:** In the first version of `KBRetriever`, `_tokenize()` extracted `[a-z0-9]+` tokens without removing common English stopwords (`the`, `is`, `in`, `or`, `you`, `can`, `any`, `right`, `now`).
- **How we caught it:** Running `python eval/run_eval.py --dry-run` showed that off-topic question #6 (`Who won the IPL?`) retrieved `['kb-006', 'kb-004', 'kb-017']` purely on `the`, out-of-KB question #10 (`Do you have a physical cafe I can visit in Bandra, Mumbai?`) matched `['kb-015', 'kb-013', 'kb-014']` on `you`, `can`, `in`, and discount question #13 ranked `kb-017` above the actual promo entry `kb-012`.
- **How we fixed it:** Added a `STOPWORDS` filter in `_tokenize()` and removed the fallback that forced a random `top-1` entry when BM25 score was `0.0`. Off-topic and out-of-KB queries now return `[]` (`(No matching knowledge base entries found.)`), discount question #13 ranks `kb-012` at #1, and average offline system-prompt size dropped from 284.3 to 256.3 est. tokens (75.8% reduction vs. baseline).

### 2. SQLite `UPPER(...)` + `OR` Defeated B-Tree Indexes at 1 Lakh Orders (`support_tool/db.py`)
- **What went wrong:** The initial lookup query used `WHERE UPPER(order_id) = ? OR UPPER(awb) = ? OR customer_phone = ?`. Even though `order_id` (`PRIMARY KEY`), `awb`, and `customer_phone` all had B-tree indexes, wrapping columns in `UPPER(...)` and combining three columns with `OR` forced SQLite into a full-table scan.
- **How we caught it:** We ran a 100,000-row (1 lakh orders) SQLite benchmark. Lookups took **56.25–58.03 ms** instead of sub-millisecond B-tree seeks.
- **How we fixed it:** Normalized the search string to uppercase in Python (`q_upper = q.upper()`) and rewrote the lookup as a `UNION` of three direct indexed equality seeks (`WHERE order_id = ?`, `WHERE awb = ?`, `WHERE customer_phone = ?`). Re-running the 100,000-row benchmark dropped latency to **0.44 ms** (Order ID), **0.15 ms** (AWB), and **0.14 ms** (Phone) — over **120x faster**.

### 3. Synthetic Order Generator Shadowed Seed Customer Tickets (`scripts/generate_data.py`)
- **What went wrong:** `generate_data.py` initially sampled random orders from all 420 customers, including the 3 seed customers (`9876500011` Asha R, `9876500022` Rohit K, `9876500033` Meera S). That added a random December order (`DB10841`) to Asha R, shadowing `DB10233` (`packed`) and `DB10231` (`shipped`, >7 days old) when inspecting seed ticket `T501`.
- **How we caught it:** `pytest` caught the mismatch in `test_search_by_phone_order_id_awb_and_newest_first` (`DB10841 != DB10233`).
- **How we fixed it:** Restricted random synthetic order generation to `customers[3:]`, keeping the 3 seed customers deterministic (`DB10231`–`DB10234`) while still giving ~417 other customers realistic multi-order histories across 1,000 rows.

---

## 1 Decision Made Against the AI's Initial Suggestion (and Why)

### Pure-Python BM25 + Hinglish Synonym Map Instead of Vector Embeddings
- **AI's initial idea:** Use dense embeddings (e.g., Gemini/OpenAI embedding API or `sentence-transformers` + FAISS) for semantic KB retrieval.
- **Decision made instead:** Built a zero-dependency pure-Python **BM25 retriever** paired with a small domain-specific **Hinglish-to-English synonym map** (`kitne din chalega`, `kab milega`, `mera order`, `paise wapas`, `sasta/chhoot`, etc.) plus a keyword safety guard that always includes `kb-003` for medical queries.
- **Why:**
  1. Our KB has 17 concise entries (~1 KB each). Dense embeddings would add either extra API latency/cost per user query or ~500 MB+ of local ML weights for negligible gain.
  2. BM25 + Hinglish expansion runs in **<1 ms**, works completely offline with zero extra packages, has predictable failure modes we can inspect directly with `--dry-run`, and achieved **15/15** expected top-3 retrieval & routing accuracy on `eval/questions.txt`.
