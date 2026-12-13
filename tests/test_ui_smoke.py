"""Headless Streamlit AppTest smoke tests for Triage, History, and Metrics pages."""

from dataclasses import replace
import json
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from src.config import settings
from src.schemas import ExtractedInvoice, ExtractionOutcome, LineItem, SourceSnippets

APP_PATH = str(Path(__file__).resolve().parent.parent / "app.py")


def _fake_safe_outcome() -> ExtractionOutcome:
    return ExtractionOutcome(
        ok=True,
        invoice=ExtractedInvoice(
            vendor="Oakwood Office Supplies Ltd",
            invoice_number="INV-00123",
            invoice_date="2026-11-20",
            due_date="2026-12-20",
            currency="GBP",
            line_items=[
                LineItem(description="Paper", quantity=10, unit_price=25.0, line_total=250.0)
            ],
            subtotal=250.0,
            tax=50.0,
            total=300.0,
            document_type="invoice",
            source_snippets=SourceSnippets(vendor="Oakwood Office Supplies Ltd"),
        ),
    )


def _fake_bad_math_outcome() -> ExtractionOutcome:
    return ExtractionOutcome(
        ok=True,
        invoice=ExtractedInvoice(
            vendor="Apex Roadworks Ltd",
            invoice_number="ARE-902",
            invoice_date="2026-11-29",
            due_date="2026-12-29",
            currency="GBP",
            line_items=[
                LineItem(description="Cones", quantity=10, unit_price=50.0, line_total=500.0)
            ],
            subtotal=500.0,
            tax=100.0,
            total=650.0,  # Wrong: 500 + 100 != 650
            document_type="invoice",
        ),
    )


def test_ui_safe_approve_and_block_duplicate(tmp_path, monkeypatch):
    db_file = str(tmp_path / "test_ui.db")
    new_settings = replace(settings, db_path=db_file)
    monkeypatch.setattr("src.storage.settings", new_settings)
    monkeypatch.setattr("app.settings", new_settings)

    with patch("src.extractor.extract_invoice", return_value=_fake_safe_outcome()):
        at = AppTest.from_file(APP_PATH, default_timeout=15)
        at.run()
        assert not at.exception

        # 1. Upload SAFE invoice
        at.get("file_uploader")[0].set_value(("inv1.pdf", b"pdf-bytes-1", "application/pdf")).run()
        assert not at.exception
        assert any("SAFE TO APPROVE" in el.value for el in at.success)

        # Approve SAFE invoice
        approve_btn = [b for b in at.button if b.label == "Approve for Payment"][0]
        assert not approve_btn.disabled
        approve_btn.click().run()
        assert any("Decision recorded: APPROVED" in el.value for el in at.success)

        # 2. Upload exact duplicate -> BLOCK, Approve button disabled
        at.get("file_uploader")[0].set_value(("inv1_dup.pdf", b"pdf-bytes-1", "application/pdf")).run()
        assert not at.exception
        assert any("BLOCK" in el.value for el in at.error)
        approve_btn_dup = [b for b in at.button if b.label == "Approve for Payment"][0]
        assert approve_btn_dup.disabled


def test_ui_needs_review_reason_and_edit_revalidate(tmp_path, monkeypatch):
    db_file = str(tmp_path / "test_ui_2.db")
    new_settings = replace(settings, db_path=db_file)
    monkeypatch.setattr("src.storage.settings", new_settings)
    monkeypatch.setattr("app.settings", new_settings)

    with patch("src.extractor.extract_invoice", return_value=_fake_bad_math_outcome()):
        at = AppTest.from_file(APP_PATH, default_timeout=15)
        at.run()

        # Upload NEEDS REVIEW invoice
        at.get("file_uploader")[0].set_value(("bad.pdf", b"pdf-bad-math", "application/pdf")).run()
        assert any("NEEDS REVIEW" in el.value for el in at.warning)

        # Trying to approve without a typed reason fails with error
        approve_btn = [b for b in at.button if b.label == "Approve for Payment"][0]
        approve_btn.click().run()
        assert any("typed reason is required" in el.value for el in at.error)

        # Edit Total from 650.00 to 600.00 and click Re-run Validation
        total_input = [n for n in at.number_input if n.label == "Total"][0]
        total_input.set_value(600.00)
        reval_btn = [b for b in at.button if b.label == "Re-run Validation"][0]
        reval_btn.click().run()
        assert not at.exception
        assert any("SAFE TO APPROVE" in el.value for el in at.success), (
            f"warnings={[w.value for w in at.warning]}, errors={[e.value for e in at.error]}"
        )

        # Approve now succeeds and writes to audit log
        approve_btn = [b for b in at.button if b.label == "Approve for Payment"][0]
        approve_btn.click().run()
        assert any("Decision recorded: APPROVED" in el.value for el in at.success)


def test_ui_history_and_metrics_pages(tmp_path, monkeypatch):
    db_file = str(tmp_path / "test_ui_3.db")
    results_file = str(tmp_path / "results.json")
    new_settings = replace(settings, db_path=db_file, results_path=results_file)
    monkeypatch.setattr("src.storage.settings", new_settings)
    monkeypatch.setattr("app.settings", new_settings)

    with open(results_file, "w", encoding="utf-8") as f:
        json.dump(
            {
                "model": "gemini-2.5-flash",
                "run_at": "2026-12-13 00:00:00 UTC",
                "total_invoices": 10,
                "false_safe_count": 0,
                "false_safe_rate": 0.0,
                "false_flag_count": 0,
                "false_flag_rate": 0.0,
                "results": [],
            },
            f,
        )

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()

    # Switch to History page
    at.sidebar.radio[0].set_value("History").run()
    assert not at.exception
    assert any("Invoice History" in h.value for h in at.title)

    # Switch to Metrics page
    at.sidebar.radio[0].set_value("Metrics").run()
    assert not at.exception
    assert any("Evaluation Metrics" in h.value for h in at.title)
    assert len(at.metric) == 3


def test_ui_clean_db_unapproved_blocks_exact_and_reformatted(tmp_path, monkeypatch):
    """AppTest clean-DB proof: unapproved 01 blocks 07 and 08 with exact banner."""
    db_file = str(tmp_path / "clean_ui.db")
    new_settings = replace(settings, db_path=db_file)
    monkeypatch.setattr("src.storage.settings", new_settings)
    monkeypatch.setattr("app.settings", new_settings)

    test_dir = Path(__file__).resolve().parent.parent / "test_invoices"
    bytes_01 = (test_dir / "01_clean_digital.pdf").read_bytes()
    bytes_07 = (test_dir / "07_exact_duplicate.pdf").read_bytes()
    bytes_08 = (test_dir / "08_reformatted_duplicate.pdf").read_bytes()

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

    outcomes = iter([
        ExtractionOutcome(ok=True, invoice=inv_01),
        ExtractionOutcome(ok=True, invoice=inv_01),
        ExtractionOutcome(ok=True, invoice=inv_08),
    ])

    with patch("src.extractor.extract_invoice", side_effect=lambda *a, **kw: next(outcomes)):
        at = AppTest.from_file(APP_PATH, default_timeout=15)
        at.run()

        # Process 01 without approving
        at.get("file_uploader")[0].set_value(("01_clean_digital.pdf", bytes_01, "application/pdf")).run()
        assert any("SAFE TO APPROVE" in el.value for el in at.success)

        # Process 07 exact duplicate -> BLOCK - probable duplicate
        at.get("file_uploader")[0].set_value(("07_exact_duplicate.pdf", bytes_07, "application/pdf")).run()
        assert any("BLOCK - probable duplicate" in el.value for el in at.error)
        assert any("INV-00123" in el.value for el in at.info)

        # Process 08 reformatted duplicate -> BLOCK - probable duplicate
        at.get("file_uploader")[0].set_value(("08_reformatted_duplicate.pdf", bytes_08, "application/pdf")).run()
        assert any("BLOCK - probable duplicate" in el.value for el in at.error)
        assert any("INV-00123" in el.value for el in at.info)
