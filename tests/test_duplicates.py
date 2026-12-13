"""Unit tests for duplicate detection, normalisation, and fuzzy matching."""

from src.duplicates import (
    check_duplicates,
    compute_file_hash,
    normalise_invoice_number,
    normalise_vendor,
)
from src.schemas import ExtractedInvoice, ExtractionOutcome, TriageStatus
from src.validator import decide_status


def test_normalise_invoice_number_variants():
    assert normalise_invoice_number("INV-00123") == "123"
    assert normalise_invoice_number("INV 00123") == "123"
    assert normalise_invoice_number("#00123") == "123"
    assert normalise_invoice_number("Invoice: 000123") == "123"
    assert normalise_invoice_number("123") == "123"


def test_normalise_vendor_suffixes():
    assert normalise_vendor("Oakwood Office Supplies Ltd") == "oakwood office supplies"
    assert normalise_vendor("Oakwood Office Supplies Limited") == "oakwood office supplies"
    assert normalise_vendor("Oakwood Office Supplies, PLC.") == "oakwood office supplies"


def test_exact_file_hash_blocks():
    file_bytes = b"fake-pdf-content-1"
    fhash = compute_file_hash(file_bytes)
    existing = [
        {
            "id": 1,
            "file_hash": fhash,
            "vendor": "Oakwood Office Supplies Ltd",
            "invoice_number": "INV-00123",
            "total": 900.0,
            "invoice_date": "2026-11-20",
            "processed_at": "2026-12-01 10:00:00 UTC",
            "decision": "APPROVED",
            "decided_by": "J. Smith",
        }
    ]
    dup = check_duplicates(fhash, None, existing)
    assert dup is not None
    assert dup.kind == "exact_hash"

    res = decide_status(ExtractionOutcome(ok=False, error="unparsed"), duplicate_match=dup)
    assert res.status == TriageStatus.BLOCK


def test_normalised_id_duplicate_blocks():
    existing = [
        {
            "id": 1,
            "file_hash": "other-hash",
            "vendor": "Oakwood Office Supplies Ltd",
            "normalised_vendor": "oakwoodofficesupplies",
            "invoice_number": "INV-00123",
            "normalised_invoice_number": "123",
            "total": 900.0,
            "invoice_date": "2026-11-20",
            "processed_at": "2026-12-01 10:00:00 UTC",
            "decision": "APPROVED",
            "decided_by": "J. Smith",
        }
    ]
    inv = ExtractedInvoice(
        vendor="Oakwood Office Supplies Limited",
        invoice_number="123",
        invoice_date="2026-11-20",
        currency="GBP",
        total=900.0,
        document_type="invoice",
    )
    dup = check_duplicates("new-hash", inv, existing)
    assert dup is not None
    assert dup.kind == "normalised_id"
    assert "J. Smith" in dup.reason


def test_near_duplicate_reissue_flags_needs_review():
    existing = [
        {
            "id": 1,
            "file_hash": "other-hash",
            "vendor": "Oakwood Office Supplies Ltd",
            "invoice_number": "INV-00123",
            "total": 900.0,
            "invoice_date": "2026-11-20",
            "processed_at": "2026-12-01 10:00:00 UTC",
            "decision": "APPROVED",
            "decided_by": "J. Smith",
        }
    ]
    inv = ExtractedInvoice(
        vendor="Oakwood Ofice Supplies Ltd",
        invoice_number="INV-00124",
        invoice_date="2026-11-25",
        due_date="2026-12-25",
        currency="GBP",
        subtotal=750.0,
        tax=150.0,
        total=900.0,
        document_type="invoice",
    )
    dup = check_duplicates("new-hash", inv, existing)
    assert dup is not None
    assert dup.kind == "near_duplicate"
    assert "re-issue" in dup.reason.lower()

    res = decide_status(ExtractionOutcome(ok=True, invoice=inv), duplicate_match=dup)
    assert res.status == TriageStatus.NEEDS_REVIEW


def test_clean_db_unapproved_blocks_exact_and_reformatted_while_rejected_does_not(tmp_path):
    """Process 01 without approving; 07 and 08 must BLOCK; rejected must not block."""
    from pathlib import Path
    from src.storage import InvoiceStore

    store = InvoiceStore(db_path=str(tmp_path / "clean.db"))
    test_dir = Path(__file__).resolve().parent.parent / "test_invoices"

    bytes_01 = (test_dir / "01_clean_digital.pdf").read_bytes()
    hash_01 = compute_file_hash(bytes_01)
    inv_01 = ExtractedInvoice(
        vendor="Oakwood Office Supplies Ltd",
        invoice_number="INV-00123",
        invoice_date="2026-11-20",
        due_date="2026-12-20",
        currency="GBP",
        subtotal=750.0,
        tax=150.0,
        total=900.0,
        document_type="invoice",
    )
    res_01 = decide_status(
        ExtractionOutcome(ok=True, invoice=inv_01),
        duplicate_match=check_duplicates(hash_01, inv_01, store.list_duplicate_candidates()),
    )
    assert res_01.status == TriageStatus.SAFE
    id_01 = store.save_processed_invoice("01_clean_digital.pdf", hash_01, inv_01, res_01.status)
    # Intentionally DO NOT approve id_01 (remains PENDING)

    # 07 exact duplicate -> BLOCK, reason names original invoice
    bytes_07 = (test_dir / "07_exact_duplicate.pdf").read_bytes()
    hash_07 = compute_file_hash(bytes_07)
    dup_07 = check_duplicates(hash_07, inv_01, store.list_duplicate_candidates())
    res_07 = decide_status(ExtractionOutcome(ok=True, invoice=inv_01), duplicate_match=dup_07)
    assert res_07.status == TriageStatus.BLOCK
    assert f"#{id_01}" in dup_07.reason
    assert "INV-00123" in dup_07.reason

    # 08 reformatted duplicate -> BLOCK, reason names original invoice
    bytes_08 = (test_dir / "08_reformatted_duplicate.pdf").read_bytes()
    hash_08 = compute_file_hash(bytes_08)
    inv_08 = ExtractedInvoice(
        vendor="Oakwood Office Supplies Limited",
        invoice_number="123",
        invoice_date="2026-11-20",
        due_date="2026-12-20",
        currency="GBP",
        subtotal=750.0,
        tax=150.0,
        total=900.0,
        document_type="invoice",
    )
    dup_08 = check_duplicates(hash_08, inv_08, store.list_duplicate_candidates())
    res_08 = decide_status(ExtractionOutcome(ok=True, invoice=inv_08), duplicate_match=dup_08)
    assert res_08.status == TriageStatus.BLOCK
    assert f"#{id_01}" in dup_08.reason
    assert "INV-00123" in dup_08.reason

    # If id_01 is REJECTED, a re-upload must NOT be blocked
    store.record_decision(id_01, "REJECTED", "A. Clerk", TriageStatus.SAFE, "Rescanning")
    dup_after_reject = check_duplicates(hash_01, inv_01, store.list_duplicate_candidates())
    assert dup_after_reject is None
