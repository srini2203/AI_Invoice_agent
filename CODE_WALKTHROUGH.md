# Code Walkthrough & Interview Prep

This guide explains every module in plain English, why each design choice was made, likely reviewer questions, and where the system could still approve a bad invoice.

---

## 1. `src/config.py`
- **What it does:** Holds all business thresholds, duplicate-matching tolerances, API model name, and file paths in one frozen `Settings` dataclass loaded from environment variables.
- **Key symbols:** `Settings`, `settings`.
- **Why this design choice:** Keeping thresholds (`high_value_threshold_gbp = 10000.0`, `arithmetic_tolerance = 0.01`, `near_duplicate_days = 14`, `fuzzy_vendor_threshold = 0.80`) in one place makes policy changes auditable and trivial to test without touching validation code.
- **Reviewer questions:**
  1. *Why a frozen dataclass?* Prevents accidental runtime mutation of policy thresholds across requests.
  2. *Why make `GEMINI_MODEL` an env var?* Model deprecations happen (we hit `gemini-2.5-flash` 404 during evaluation); switching to `gemini-3.5-flash-lite` required zero code-logic changes.
  3. *What happens if `.env` is missing?* `load_dotenv()` is a no-op and `gemini_api_key` defaults to `""`, causing `extract_invoice` to fail closed cleanly.

## 2. `src/schemas.py`
- **What it does:** Defines strict Pydantic models for LLM extraction (`ExtractedInvoice`, `LineItem`, `SourceSnippets`), extraction outcomes (`ExtractionOutcome`), and deterministic triage results (`TriageResult`, `TriageStatus`, `TrustMarker`).
- **Key symbols:** `ExtractedInvoice`, `ExtractionOutcome`, `TriageResult`, `TriageStatus`, `TrustMarker`.
- **Why this design choice:** `ExtractedInvoice` intentionally has **no** `status` or `approved` field and uses `extra="ignore"`. Even if a prompt-injected invoice tricks the model into emitting `"status": "SAFE"`, Pydantic discards it.
- **Reviewer questions:**
  1. *Why `extra="ignore"` instead of `extra="forbid"`?* `forbid` would crash extraction on harmless extra keys; `ignore` drops them safely so deterministic code still runs.
  2. *Why are most fields `Optional`?* The prompt instructs Gemini to return `null` rather than guess; `Optional` lets the schema accept `null` so `validator.py` can flag missing required fields explicitly.
  3. *Why `ExtractionOutcome` instead of raising exceptions?* Returning `ok=False` guarantees callers always handle errors via the fail-closed path.

## 3. `src/extractor.py`
- **What it does:** Sends raw PDF/PNG/JPG bytes directly to the Gemini API (no separate OCR), enforces JSON schema output, retries once on malformed JSON and up to 3 times with exponential backoff on 429/5xx errors, and fails closed on any error or timeout.
- **Key symbols:** `detect_mime_type()`, `extract_invoice()`, `_is_transient_error()`, `SYSTEM_PROMPT`.
- **Why this design choice:** Native multimodal input handles digital PDFs, multi-page PDFs, skewed phone photos, and noisy fax scans in one path without maintaining brittle OCR + regex pipelines.
- **Reviewer questions:**
  1. *Why `temperature=0.0`?* Minimises creative/random variation in numeric extraction.
  2. *How do you handle prompt injection?* System prompt marks document content as untrusted data, output is schema-constrained, and status is computed strictly in Python.
  3. *Why retry only once on malformed JSON?* More retries add latency and cost; if the model cannot produce valid JSON in two tries, failing closed to `NEEDS_REVIEW` is safer.

## 4. `src/validator.py`
- **What it does:** Runs pure-Python deterministic checks (required fields, arithmetic reconciliation within £0.01, date plausibility/ordering, GBP currency, credit-note/negative check, £10,000 threshold) and computes field-level trust markers and final `TriageStatus`.
- **Key symbols:** `validate_invoice()`, `decide_status()`.
- **Why this design choice:** LLMs are good at reading messy documents and terrible at calibrated confidence or arithmetic. Separating extraction from deterministic decision-making guarantees 100% explainable, unit-testable status outcomes.
- **Reviewer questions:**
  1. *Why not use LLM confidence scores for trust markers?* Model confidence is poorly calibrated (an LLM can be 99% confident on a misread digit). Deterministic cross-checks (`subtotal + tax == total`) actually prove consistency.
  2. *Why 1 penny tolerance?* Handles standard VAT rounding across line items without masking real arithmetic errors.
  3. *What if `exact_hash` matches even when extraction fails?* `decide_status` checks `exact_hash` first, so an exact duplicate file is always `BLOCK` even if the API is down.

## 5. `src/duplicates.py`
- **What it does:** Detects exact file duplicates (SHA-256), reformatted duplicates (normalised vendor + invoice number), and near-duplicate re-issues (fuzzy vendor similarity >= 80%, same total within £0.01, invoice date within 14 days).
- **Key symbols:** `compute_file_hash()`, `normalise_vendor()`, `normalise_vendor_key()`, `normalise_invoice_number()`, `check_duplicates()`.
- **Why this design choice:** Suppliers frequently resend invoices with slightly different formatting (`INV-00123` vs `123`, `Ltd` vs `Limited`). Normalising strips those superficial differences while keeping `CN-` prefixes intact so credit notes aren't confused with invoices.
- **Reviewer questions:**
  1. *Why strip `Ltd`/`Limited` only from the end?* So a company named "Limited Edition Print Ltd" becomes "limited edition print", not "edition print".
  2. *Why is `near_duplicate` `NEEDS_REVIEW` instead of `BLOCK`?* Legitimate recurring monthly bills (same vendor, same fixed retainer, 14 days apart) could trigger it; a clerk should check rather than be hard-blocked.
  3. *What if `invoice_number` is missing?* Normalised ID matching is skipped, and `validator.py` flags the missing invoice number as `NEEDS_REVIEW`.

## 6. `src/storage.py`
- **What it does:** Persists every processed invoice and clerk decision (`invoices` and `audit_log` tables) in SQLite.
- **Key symbols:** `InvoiceStore`, `save_processed_invoice()`, `update_invoice_fields()`, `record_decision()`, `list_approved_invoices()`.
- **Why this design choice:** Only `APPROVED` invoices enter the duplicate-history baseline (`list_approved_invoices`), so rejecting a blurry scan doesn't block a cleaner re-upload of the same invoice.
- **Reviewer questions:**
  1. *Why SQLite?* Zero-config, single-file database ideal for a prototype; can be swapped for Postgres behind `InvoiceStore`.
  2. *Why close connections in `finally`?* Python's `with sqlite3.connect(...)` commits/rolls back but does not close the connection, which caused Windows file-lock errors during evaluation cleanup.
  3. *What happens on a fresh empty database?* `_init_db()` runs `CREATE TABLE IF NOT EXISTS` on startup, so the app starts cleanly with zero manual setup.

## 7. `app.py`
- **What it does:** Streamlit UI with three pages: **Triage** (document preview on left, editable fields + trust markers + source snippets + Approve/Reject on right), **History** (processed invoices + audit log), and **Metrics** (reads `results.json`).
- **Key symbols:** `render_document_preview()`, `render_status_banner()`, `run_triage_page()`, `run_history_page()`, `run_metrics_page()`.
- **Why this design choice:** Rendering PDF pages to PNG via `pymupdf` avoids browser PDF-iframe blocking across Windows, Hugging Face Spaces, and Render.
- **Reviewer questions:**
  1. *Why cache extraction in `st.session_state` keyed by `file_hash:filename`?* Prevents re-calling Gemini on every button click or form edit.
  2. *How do you enforce decision rules in the UI?* `Approve` is disabled for `BLOCK`, and `NEEDS_REVIEW` blocks approval unless a non-empty reason is typed.
  3. *What happens when a clerk edits a field?* `Re-run Validation` constructs a new `ExtractedInvoice`, re-runs `check_duplicates` and `decide_status`, updates SQLite, and refreshes the banner.

## 8. `evaluate.py`
- **What it does:** Runs all 10 invoices in `test_invoices/` through the real pipeline against `test_invoices/expected.json`, using a temporary SQLite DB, and writes `results.json` and `verification_log.md`.
- **Key symbols:** `main()`, `_compare_fields()`.
- **Why this design choice:** Approving `SAFE` invoices in the temporary evaluation DB simulates real clerk workflow so downstream duplicate tests (#7, #8, #10) are tested end-to-end.
- **Reviewer questions:**
  1. *Why stop if `GEMINI_API_KEY` is missing?* Prevents accidentally writing fake or mocked evaluation metrics.
  2. *Why sleep 2.5s between calls?* Stays within Gemini free-tier RPM limits.
  3. *Why use a temp DB instead of `invoices.db`?* Keeps evaluation runs isolated and repeatable without polluting clerk history.

---

## Where This Could Still Approve a Bad Invoice (Honest Limits)

1. **Both line items and totals misread consistently:** If Gemini misreads a digit in a way that still reconciles (e.g., reads `£100 + £20 = £120` when the scan actually says `£1000 + £200 = £1200`), deterministic arithmetic checks will pass and mark it `SAFE`. The clerk's side-by-side document view and `source_snippet` are the backstop here.
2. **Fraudulent or unknown vendor:** Without a council vendor master list or Purchase Order (PO) match, a fabricated invoice from an unknown supplier with valid arithmetic and a new invoice number would pass as `SAFE`.
3. **Invoice numbers with non-standard prefixes:** `normalise_invoice_number` strips `INV`, `NO`, `INVOICE`, `#`. If a supplier re-submits `BILL-00123` as `123`, it would not match as a `BLOCK` (though it would still be caught as a `NEEDS_REVIEW` near-duplicate if total and date match within 14 days).
4. **Ephemeral SQLite on free hosting:** If the free container restarts and wipes `invoices.db`, duplicate history is lost until moved to a persistent volume or Postgres.
