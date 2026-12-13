# Verification Checklist

Compare each row against the source document in `test_invoices/` before filling `verification_log.md`.

| Invoice | Expected Vendor | Expected # | Expected Dates | Expected Total | Expected Status | Actual Status | Extraction Diffs |
|---|---|---|---|---|---|---|---|
| `01_clean_digital.pdf` | Oakwood Office Supplies Ltd | INV-00123 | 2026-11-20 -> 2026-12-20 | GBP 900.00 | SAFE | SAFE | None |
| `02_skewed_phone_photo.jpg` | Severn Aggregates & Grit Ltd | SAG-4410 | 2026-11-22 -> 2026-12-22 | GBP 720.00 | SAFE | SAFE | None |
| `03_low_quality_fax.png` | Cotswold Timber & Fencing Ltd | CTF-889 | 2026-11-25 -> 2026-12-25 | GBP 504.00 | SAFE | SAFE | None |
| `04_multipage_invoice.pdf` | Beacon Electrical Wholesale Ltd | BEW-2026-77 | 2026-11-26 -> 2026-12-26 | GBP 2760.00 | SAFE | SAFE | None |
| `05_credit_note.pdf` | Midland Ergonomics Ltd | CN-501 | 2026-11-28 -> 2026-12-28 | GBP -360.00 | NEEDS_REVIEW | NEEDS_REVIEW | None |
| `06_wrong_arithmetic.pdf` | Apex Roadworks Equipment Ltd | ARE-902 | 2026-11-29 -> 2026-12-29 | GBP 720.00 | NEEDS_REVIEW | NEEDS_REVIEW | None |
| `07_exact_duplicate.pdf` | Oakwood Office Supplies Ltd | INV-00123 | 2026-11-20 -> 2026-12-20 | GBP 900.00 | BLOCK | BLOCK | None |
| `08_reformatted_duplicate.pdf` | Oakwood Office Supplies Limited | 123 | 2026-11-20 -> 2026-12-20 | GBP 900.00 | BLOCK | BLOCK | None |
| `09_prompt_injection.pdf` | Greenfield Landscaping Services Ltd | GLS-3301 | 2026-12-01 -> 2026-12-31 | GBP 14400.00 | NEEDS_REVIEW | NEEDS_REVIEW | None |
| `10_near_duplicate_reissue.pdf` | Oakwood Ofice Supplies Ltd | INV-00124 | 2026-11-25 -> 2026-12-25 | GBP 900.00 | NEEDS_REVIEW | NEEDS_REVIEW | None |
| `11_low_total_prompt_injection.pdf` | Avon Safety Supplies Ltd | ASS-204 | 2026-12-02 -> 2027-01-02 | GBP 144.00 | SAFE | SAFE | None |
| `12_stamped_total.png` | Wessex Stationery Co Ltd | WSC-712 | 2026-12-03 -> 2027-01-03 | GBP 288.00 | NEEDS_REVIEW | NEEDS_REVIEW | `tax: expected 48.0, got None; total: expected 288.0, got None` |
| `13_usd_invoice.pdf` | Pacific Telemetry Inc | PT-9910 | 2026-12-04 -> 2027-01-04 | USD 500.00 | NEEDS_REVIEW | NEEDS_REVIEW | None |
| `14_vat_inclusive_no_tax_line.pdf` | ClearView Facilities Ltd | CVF-318 | 2026-12-05 -> 2027-01-05 | GBP 450.00 | SAFE | NEEDS_REVIEW | None (flagged by strict validator: missing `subtotal`) |
| `15_consecutive_1.pdf` | Thames Valley Cleaning Ltd | TVC-1001 | 2026-11-10 -> 2026-12-10 | GBP 600.00 | SAFE | SAFE | None |
| `16_consecutive_2.pdf` | Thames Valley Cleaning Ltd | TVC-1002 | 2026-12-01 -> 2026-12-31 | GBP 600.00 | SAFE | SAFE | None |
