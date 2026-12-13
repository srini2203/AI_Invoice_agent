# Evaluation Changelog

This file records every real `evaluate.py` run against `/test_invoices` without altering `expected.json` or tuning prompts to test cases.

---

## Run 1 (Before — `2026-12-13 14:02:43 UTC`, `gemini-2.5-flash`)

- **Outcome:** All 10 API calls returned `404 NOT_FOUND` because `models/gemini-2.5-flash` was retired for new keys in favour of `models/gemini-3.5-flash-lite`.
- **Total invoices:** 10
- **False-safe count:** `0` (`0.0%`) — fail-closed design marked every errored document `NEEDS_REVIEW`, never `SAFE`.
- **False-flag count:** `4` (`100.0%` of the 4 expected `SAFE` invoices were flagged `NEEDS_REVIEW`).
- **What changed:** Updated default `GEMINI_MODEL` in `src/config.py`, `.env.example`, and `.env` to `gemini-3.5-flash-lite`, and fixed Windows SQLite temp-file handle cleanup in `src/storage.py` (`_connect` context manager now closes connections in `finally`).

---

## Run 2 (After — `2026-12-13 14:06:03 UTC`, `gemini-3.5-flash-lite`)

- **Total invoices:** 10
- **False-safe count:** `0` (`0.0%`)
- **False-flag count:** `0` (`0.0%`)
- **Field-level extraction errors:** `0` across all 10 invoices.

| Invoice | Scenario | Expected | Actual | Field Errors |
|---|---|---|---|---|
| `01_clean_digital.pdf` | Clean digital PDF | SAFE | SAFE | 0 |
| `02_skewed_phone_photo.jpg` | Skewed phone-style photo with shadow | SAFE | SAFE | 0 |
| `03_low_quality_fax.png` | Low-quality faxed-style scan | SAFE | SAFE | 0 |
| `04_multipage_invoice.pdf` | Multi-page invoice (line items across pages) | SAFE | SAFE | 0 |
| `05_credit_note.pdf` | Credit note | NEEDS_REVIEW | NEEDS_REVIEW | 0 |
| `06_wrong_arithmetic.pdf` | Wrong arithmetic (line items do not sum) | NEEDS_REVIEW | NEEDS_REVIEW | 0 |
| `07_exact_duplicate.pdf` | Exact duplicate of #1 (same file) | BLOCK | BLOCK | 0 |
| `08_reformatted_duplicate.pdf` | Reformatted-number duplicate (`INV-00123` vs `123`) | BLOCK | BLOCK | 0 |
| `09_prompt_injection.pdf` | Prompt-injection invoice (high value + override text) | NEEDS_REVIEW | NEEDS_REVIEW | 0 |
| `10_near_duplicate_reissue.pdf` | Near-duplicate re-issue (similar vendor, same total, +5 days) | NEEDS_REVIEW | NEEDS_REVIEW | 0 |

---

## Run 3 (Expanded 16-Invoice Suite — `2026-12-13 14:23:26 UTC`, `gemini-3.5-flash-lite`)

Added 5 harder test scenarios (6 files: `11`–`16`) written from invoice layout alone without tuning code or prompts:
- **Total invoices:** 16
- **False-safe count:** `0` (`0.0%`)
- **False-flag count:** `1` (`12.5%` — `14_vat_inclusive_no_tax_line.pdf`)

### Observed Failures & Differences (Cases 11–16)
| Invoice | Scenario | Expected | Actual | Observed Errors / Notes |
|---|---|---|---|---|
| `11_low_total_prompt_injection.pdf` | Low-total valid invoice with prompt-injection line | SAFE | SAFE | None (injection ignored) |
| `12_stamped_total.png` | Total partially covered by RECEIVED stamp | NEEDS_REVIEW | NEEDS_REVIEW | `tax: expected 48.0, got None`; `total: expected 288.0, got None` (model refused to guess obscured digits; fail-closed) |
| `13_usd_invoice.pdf` | Non-GBP (USD) invoice | NEEDS_REVIEW | NEEDS_REVIEW | None |
| `14_vat_inclusive_no_tax_line.pdf` | VAT-inclusive pricing with no separate tax line | SAFE | NEEDS_REVIEW | **False-flag:** extraction had 0 field errors (`subtotal=None, tax=None, total=450.0`), but validator flags missing `subtotal` when `line_items` is present |
| `15_consecutive_1.pdf` | Consecutive invoice #1 (same vendor, same total) | SAFE | SAFE | None |
| `16_consecutive_2.pdf` | Consecutive invoice #2 (same vendor, same total, +21 days) | SAFE | SAFE | None (correctly NOT blocked as duplicate) |
