"""Streamlit Triage UI for Council Invoice Review.

Left pane: original document (PDF pages or image).
Right pane: extracted fields with deterministic trust markers, source snippets,
inline validation reasons, instant re-validation on edit, and audit-logged decisions.
"""

import json
import os
from typing import List

import pymupdf  # Render PDF pages as images
import streamlit as st

from src.config import settings
from src.duplicates import check_duplicates, compute_file_hash
from src.extractor import extract_invoice
from src.schemas import (
    ExtractedInvoice,
    ExtractionOutcome,
    LineItem,
    TriageResult,
    TriageStatus,
    TrustMarker,
)
from src.storage import InvoiceStore
from src.validator import decide_status

st.set_page_config(page_title="Council Invoice Triage", layout="wide")

TRUST_BADGE = {
    TrustMarker.VERIFIED: "✅ verified",
    TrustMarker.UNCHECKED: "⚪ unchecked",
    TrustMarker.FAILED: "❌ failed",
}


def render_document_preview(file_bytes: bytes, filename: str) -> None:
    """Render PDF pages or image bytes in the left column."""
    if filename.lower().endswith(".pdf"):
        try:
            doc = pymupdf.open(stream=file_bytes, filetype="pdf")
            for idx, page in enumerate(doc):
                pix = page.get_pixmap(dpi=150)
                st.image(
                    pix.tobytes("png"),
                    caption=f"Page {idx + 1} of {len(doc)}",
                    width="stretch",
                )
        except Exception as exc:
            st.error(f"Could not render PDF preview: {exc}")
    else:
        st.image(file_bytes, caption=filename, width="stretch")


def render_status_banner(result: TriageResult) -> None:
    """Display the big status banner."""
    if result.status == TriageStatus.SAFE:
        st.success("## SAFE TO APPROVE")
    elif result.status == TriageStatus.NEEDS_REVIEW:
        st.warning("## NEEDS REVIEW")
    else:
        st.error("## BLOCK - probable duplicate")


def _issues_for_field(result: TriageResult, field_name: str) -> List[str]:
    return [i.message for i in result.issues if i.field == field_name]


def _render_field_meta(field_name: str, result: TriageResult, snippet: str | None) -> None:
    marker = result.trust_markers.get(field_name, TrustMarker.UNCHECKED)
    st.caption(f"Trust: **{TRUST_BADGE[marker]}**")
    if snippet:
        st.caption(f'Source: `"{snippet}"`')
    for msg in _issues_for_field(result, field_name):
        st.error(msg)


def run_triage_page(store: InvoiceStore, clerk_name: str) -> None:
    st.title("Invoice Triage")
    st.caption(
        "This tool prevents wrong approvals. The AI extracts fields; "
        "deterministic code decides status."
    )
    if not settings.gemini_api_key:
        st.warning(
            "GEMINI_API_KEY is not set. Add it to your environment or Space secrets "
            "before uploading invoices (extraction will fail closed to NEEDS REVIEW)."
        )

    uploaded = st.file_uploader(
        "Upload a supplier invoice (PDF, PNG, or JPG)",
        type=["pdf", "png", "jpg", "jpeg"],
    )

    if uploaded is None:
        st.info("Upload an invoice to begin.")
        return

    file_bytes = uploaded.getvalue()
    file_hash = compute_file_hash(file_bytes)

    # Extract only once per uploaded file (keyed by hash + filename)
    cache_key = f"{file_hash}:{uploaded.name}"
    if st.session_state.get("active_key") != cache_key:
        with st.spinner("Extracting invoice fields with Gemini..."):
            outcome = extract_invoice(file_bytes, uploaded.name)
            candidates = store.list_duplicate_candidates()
            dup = check_duplicates(file_hash, outcome.invoice, candidates)
            triage = decide_status(outcome, duplicate_match=dup)
            invoice_id = store.save_processed_invoice(
                filename=uploaded.name,
                file_hash=file_hash,
                invoice=outcome.invoice,
                status=triage.status,
            )

        st.session_state["active_key"] = cache_key
        st.session_state["file_bytes"] = file_bytes
        st.session_state["filename"] = uploaded.name
        st.session_state["file_hash"] = file_hash
        st.session_state["outcome"] = outcome
        st.session_state["triage"] = triage
        st.session_state["invoice_id"] = invoice_id
        st.session_state["decision_saved"] = None

    outcome: ExtractionOutcome = st.session_state["outcome"]
    triage: TriageResult = st.session_state["triage"]
    invoice_id: int = st.session_state["invoice_id"]

    render_status_banner(triage)

    # Show document-level or duplicate-block alerts at the top
    for msg in _issues_for_field(triage, "document"):
        st.error(msg)
    if triage.duplicate_match:
        dm = triage.duplicate_match
        st.info(
            f"**Duplicate match ({dm.kind}):** Invoice #{dm.matched_invoice_id} | "
            f"Vendor: {dm.matched_vendor} | Number: {dm.matched_invoice_number} | "
            f"Processed: {dm.processed_at} | Approved by: {dm.decided_by or 'N/A'}"
        )

    left_col, right_col = st.columns([1, 1], gap="large")

    with left_col:
        st.subheader("Original Document")
        render_document_preview(
            st.session_state["file_bytes"], st.session_state["filename"]
        )

    with right_col:
        st.subheader("Extracted Fields & Verification")
        inv = outcome.invoice or ExtractedInvoice()
        snippets = inv.source_snippets

        with st.form("edit_fields_form"):
            vendor = st.text_input("Vendor", value=inv.vendor or "")
            _render_field_meta("vendor", triage, snippets.vendor)

            invoice_number = st.text_input(
                "Invoice Number", value=inv.invoice_number or ""
            )
            _render_field_meta("invoice_number", triage, snippets.invoice_number)

            c1, c2 = st.columns(2)
            with c1:
                invoice_date = st.text_input(
                    "Invoice Date (YYYY-MM-DD)", value=inv.invoice_date or ""
                )
                _render_field_meta("invoice_date", triage, snippets.invoice_date)
            with c2:
                due_date = st.text_input(
                    "Due Date (YYYY-MM-DD)", value=inv.due_date or ""
                )
                _render_field_meta("due_date", triage, snippets.due_date)

            c3, c4 = st.columns(2)
            with c3:
                currency = st.text_input("Currency", value=inv.currency or "")
                _render_field_meta("currency", triage, snippets.currency)
            with c4:
                doc_options = ["invoice", "credit_note"]
                doc_idx = doc_options.index(inv.document_type) if inv.document_type in doc_options else 0
                document_type = st.selectbox("Document Type", doc_options, index=doc_idx)
                _render_field_meta("document_type", triage, snippets.document_type)

            st.markdown("**Line Items**")
            line_rows = [
                {
                    "description": li.description or "",
                    "quantity": li.quantity if li.quantity is not None else 0.0,
                    "unit_price": li.unit_price if li.unit_price is not None else 0.0,
                    "line_total": li.line_total if li.line_total is not None else 0.0,
                }
                for li in inv.line_items
            ]
            edited_lines = st.data_editor(
                line_rows,
                num_rows="dynamic",
                width="stretch",
                key=f"lines_{invoice_id}",
            )
            _render_field_meta("line_items", triage, snippets.line_items)

            c5, c6, c7 = st.columns(3)
            with c5:
                subtotal = st.number_input(
                    "Subtotal",
                    value=float(inv.subtotal) if inv.subtotal is not None else 0.0,
                    step=0.01,
                    format="%.2f",
                )
                _render_field_meta("subtotal", triage, snippets.subtotal)
            with c6:
                tax = st.number_input(
                    "Tax / VAT",
                    value=float(inv.tax) if inv.tax is not None else 0.0,
                    step=0.01,
                    format="%.2f",
                )
                _render_field_meta("tax", triage, snippets.tax)
            with c7:
                total = st.number_input(
                    "Total",
                    value=float(inv.total) if inv.total is not None else 0.0,
                    step=0.01,
                    format="%.2f",
                )
                _render_field_meta("total", triage, snippets.total)

            revalidate_clicked = st.form_submit_button("Re-run Validation")

        if revalidate_clicked:
            updated_items = [
                LineItem(
                    description=row.get("description") or None,
                    quantity=row.get("quantity"),
                    unit_price=row.get("unit_price"),
                    line_total=row.get("line_total"),
                )
                for row in edited_lines
                if any(row.get(k) for k in ("description", "line_total"))
            ]
            edited_inv = ExtractedInvoice(
                vendor=vendor.strip() or None,
                invoice_number=invoice_number.strip() or None,
                invoice_date=invoice_date.strip() or None,
                due_date=due_date.strip() or None,
                currency=currency.strip().upper() or None,
                line_items=updated_items,
                subtotal=subtotal,
                tax=tax,
                total=total,
                document_type=document_type,
                source_snippets=snippets,
            )
            new_outcome = ExtractionOutcome(ok=True, invoice=edited_inv)
            candidates = [
                c for c in store.list_duplicate_candidates() if c["id"] != invoice_id
            ]
            dup = check_duplicates(
                st.session_state["file_hash"], edited_inv, candidates
            )
            new_triage = decide_status(new_outcome, duplicate_match=dup)
            store.update_invoice_fields(invoice_id, edited_inv, new_triage.status)
            st.session_state["outcome"] = new_outcome
            st.session_state["triage"] = new_triage
            st.rerun()

        # Clerk decision controls
        st.divider()
        st.subheader("Clerk Decision")
        if st.session_state.get("decision_saved"):
            st.success(f"Decision recorded: {st.session_state['decision_saved']}")

        reason = st.text_input(
            "Reason (required to approve a NEEDS REVIEW invoice, optional otherwise)",
            key=f"reason_{invoice_id}",
        )

        col_approve, col_reject = st.columns(2)
        with col_approve:
            approve_disabled = triage.status == TriageStatus.BLOCK
            if st.button(
                "Approve for Payment",
                type="primary",
                disabled=approve_disabled,
                width="stretch",
            ):
                if not clerk_name.strip():
                    st.error("Please enter your clerk name in the sidebar.")
                elif triage.status == TriageStatus.NEEDS_REVIEW and not reason.strip():
                    st.error("A typed reason is required to approve a NEEDS REVIEW invoice.")
                else:
                    store.record_decision(
                        invoice_id=invoice_id,
                        decision="APPROVED",
                        clerk_name=clerk_name.strip(),
                        status_at_time=triage.status,
                        reason=reason.strip() or None,
                    )
                    st.session_state["decision_saved"] = "APPROVED"
                    st.rerun()

        with col_reject:
            if st.button("Reject Invoice", width="stretch"):
                if not clerk_name.strip():
                    st.error("Please enter your clerk name in the sidebar.")
                else:
                    store.record_decision(
                        invoice_id=invoice_id,
                        decision="REJECTED",
                        clerk_name=clerk_name.strip(),
                        status_at_time=triage.status,
                        reason=reason.strip() or None,
                    )
                    st.session_state["decision_saved"] = "REJECTED"
                    st.rerun()


def run_history_page(store: InvoiceStore) -> None:
    st.title("Invoice History & Audit Log")
    invoices = store.list_all_invoices()
    st.subheader("Processed Invoices")
    if invoices:
        display_rows = [
            {
                "ID": r["id"],
                "File": r["filename"],
                "Vendor": r["vendor"],
                "Invoice #": r["invoice_number"],
                "Date": r["invoice_date"],
                "Total": r["total"],
                "Currency": r["currency"],
                "Status": r["status"],
                "Decision": r["decision"],
                "Approver": r["decided_by"],
                "Processed At": r["processed_at"],
            }
            for r in invoices
        ]
        st.dataframe(display_rows, width="stretch")
    else:
        st.info("No invoices processed yet.")

    st.subheader("Audit Log")
    logs = store.list_audit_log()
    if logs:
        st.dataframe(logs, width="stretch")
    else:
        st.info("No audit log entries yet.")


def run_metrics_page() -> None:
    st.title("Evaluation Metrics")
    if not os.path.exists(settings.results_path):
        st.warning(
            f"`{settings.results_path}` not found. Run `python evaluate.py` with a valid "
            "GEMINI_API_KEY to generate real evaluation metrics."
        )
        return

    with open(settings.results_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    c1, c2, c3 = st.columns(3)
    c1.metric("Test Invoices", data.get("total_invoices", 0))
    c2.metric("False-Safe Rate", f"{data.get('false_safe_rate', 0.0):.1%}")
    c3.metric("False-Flag Rate", f"{data.get('false_flag_rate', 0.0):.1%}")

    if data.get("false_safe_count", 0) > 0:
        st.error(
            f"ALERT: {data['false_safe_count']} bad invoice(s) were marked SAFE!"
        )

    st.caption(f"Model: `{data.get('model', 'unknown')}` | Run at: {data.get('run_at', '')}")
    rows = data.get("results", [])
    if rows:
        st.dataframe(rows, width="stretch")


def main() -> None:
    store = InvoiceStore()
    with st.sidebar:
        st.header("Council Accounts")
        clerk_name = st.text_input("Clerk Name", value="A. Clerk")
        page = st.radio("Navigation", ["Triage", "History", "Metrics"])

    if page == "Triage":
        run_triage_page(store, clerk_name)
    elif page == "History":
        run_history_page(store)
    else:
        run_metrics_page()


if __name__ == "__main__":
    main()
