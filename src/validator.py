"""Deterministic validation, field-level trust markers, and status decision.

The LLM never sets or influences status. All rules live here in pure Python.
"""

from datetime import date, timedelta
from typing import Dict, List, Optional

from src.config import settings
from src.schemas import (
    DuplicateMatch,
    ExtractedInvoice,
    ExtractionOutcome,
    TriageResult,
    TriageStatus,
    TrustMarker,
    ValidationIssue,
)

TOP_LEVEL_FIELDS = (
    "vendor",
    "invoice_number",
    "invoice_date",
    "due_date",
    "currency",
    "line_items",
    "subtotal",
    "tax",
    "total",
    "document_type",
)


def _parse_iso_date(value: Optional[str]) -> Optional[date]:
    if not value or not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def validate_invoice(
    invoice: ExtractedInvoice,
    today: Optional[date] = None,
) -> tuple[List[ValidationIssue], Dict[str, TrustMarker]]:
    """Run deterministic business & arithmetic checks on an ExtractedInvoice.

    Returns (issues, trust_markers). Trust markers are derived strictly from
    deterministic cross-checks, never from model confidence.
    """
    ref_today = today or date.today()
    issues: List[ValidationIssue] = []
    markers: Dict[str, TrustMarker] = {f: TrustMarker.UNCHECKED for f in TOP_LEVEL_FIELDS}

    # 1. Required fields
    if not invoice.vendor or not invoice.vendor.strip():
        issues.append(ValidationIssue(field="vendor", message="Vendor name is missing."))
        markers["vendor"] = TrustMarker.FAILED
    else:
        markers["vendor"] = TrustMarker.VERIFIED

    if not invoice.invoice_number or not invoice.invoice_number.strip():
        issues.append(
            ValidationIssue(field="invoice_number", message="Invoice number is missing.")
        )
        markers["invoice_number"] = TrustMarker.FAILED
    else:
        markers["invoice_number"] = TrustMarker.VERIFIED

    inv_date = _parse_iso_date(invoice.invoice_date)
    if not invoice.invoice_date or not invoice.invoice_date.strip():
        issues.append(
            ValidationIssue(field="invoice_date", message="Invoice date is missing.")
        )
        markers["invoice_date"] = TrustMarker.FAILED
    elif inv_date is None:
        issues.append(
            ValidationIssue(
                field="invoice_date",
                message=f"Invoice date '{invoice.invoice_date}' is not a valid YYYY-MM-DD date.",
            )
        )
        markers["invoice_date"] = TrustMarker.FAILED
    else:
        min_date = ref_today - timedelta(days=settings.max_invoice_age_days)
        max_date = ref_today + timedelta(days=settings.max_future_days)
        if inv_date < min_date:
            issues.append(
                ValidationIssue(
                    field="invoice_date",
                    message="Invoice date is older than 2 years.",
                )
            )
            markers["invoice_date"] = TrustMarker.FAILED
        elif inv_date > max_date:
            issues.append(
                ValidationIssue(
                    field="invoice_date",
                    message="Invoice date is too far in the future.",
                )
            )
            markers["invoice_date"] = TrustMarker.FAILED
        else:
            markers["invoice_date"] = TrustMarker.VERIFIED

    # 2. Due date plausibility & ordering
    if invoice.due_date is not None and invoice.due_date.strip():
        due_date = _parse_iso_date(invoice.due_date)
        if due_date is None:
            issues.append(
                ValidationIssue(
                    field="due_date",
                    message=f"Due date '{invoice.due_date}' is not a valid YYYY-MM-DD date.",
                )
            )
            markers["due_date"] = TrustMarker.FAILED
        elif inv_date is not None and due_date < inv_date:
            issues.append(
                ValidationIssue(
                    field="due_date",
                    message="Due date is earlier than the invoice date.",
                )
            )
            markers["due_date"] = TrustMarker.FAILED
        else:
            markers["due_date"] = TrustMarker.VERIFIED

    # 3. Currency check (GBP default)
    if not invoice.currency or not invoice.currency.strip():
        issues.append(
            ValidationIssue(
                field="currency",
                message="Currency is missing; expected GBP.",
            )
        )
        markers["currency"] = TrustMarker.FAILED
    elif invoice.currency.strip().upper() != settings.default_currency:
        issues.append(
            ValidationIssue(
                field="currency",
                message=f"Non-GBP currency ({invoice.currency}) requires human review.",
            )
        )
        markers["currency"] = TrustMarker.FAILED
    else:
        markers["currency"] = TrustMarker.VERIFIED

    # 4. Document type & negative/credit note checks
    if invoice.document_type == "credit_note":
        issues.append(
            ValidationIssue(
                field="document_type",
                message="Credit notes always require human review.",
            )
        )
        markers["document_type"] = TrustMarker.FAILED
    elif invoice.document_type == "invoice":
        markers["document_type"] = TrustMarker.VERIFIED
    else:
        markers["document_type"] = TrustMarker.UNCHECKED

    # 5. Total presence, negative check, and high-value threshold
    total_ok = True
    if invoice.total is None:
        issues.append(ValidationIssue(field="total", message="Invoice total is missing."))
        markers["total"] = TrustMarker.FAILED
        total_ok = False
    else:
        if invoice.total < 0:
            issues.append(
                ValidationIssue(
                    field="total",
                    message="Negative total requires human review.",
                )
            )
            markers["total"] = TrustMarker.FAILED
            total_ok = False
        if invoice.total > settings.high_value_threshold_gbp:
            issues.append(
                ValidationIssue(
                    field="total",
                    message=(
                        f"Total ({invoice.total:,.2f}) exceeds the "
                        f"GBP {settings.high_value_threshold_gbp:,.2f} approval threshold."
                    ),
                )
            )
            markers["total"] = TrustMarker.FAILED
            total_ok = False

    if invoice.subtotal is not None and invoice.subtotal < 0:
        issues.append(
            ValidationIssue(
                field="subtotal",
                message="Negative subtotal requires human review.",
            )
        )
        markers["subtotal"] = TrustMarker.FAILED

    # 6. Arithmetic reconciliation: line items -> subtotal, subtotal + tax -> total
    tol = settings.arithmetic_tolerance

    if invoice.line_items:
        missing_line_totals = [i for i in invoice.line_items if i.line_total is None]
        if missing_line_totals:
            issues.append(
                ValidationIssue(
                    field="line_items",
                    message="One or more line items are missing a line total.",
                )
            )
            markers["line_items"] = TrustMarker.FAILED
        else:
            line_sum = round(sum(i.line_total for i in invoice.line_items if i.line_total is not None), 2)
            if invoice.subtotal is None:
                issues.append(
                    ValidationIssue(
                        field="subtotal",
                        message="Subtotal is missing so line items cannot be reconciled.",
                    )
                )
                markers["subtotal"] = TrustMarker.FAILED
                markers["line_items"] = TrustMarker.FAILED
            elif abs(line_sum - invoice.subtotal) > tol:
                issues.append(
                    ValidationIssue(
                        field="line_items",
                        message=(
                            f"Line items sum to {line_sum:.2f}, which does not match "
                            f"subtotal {invoice.subtotal:.2f}."
                        ),
                    )
                )
                markers["line_items"] = TrustMarker.FAILED
                markers["subtotal"] = TrustMarker.FAILED
            else:
                markers["line_items"] = TrustMarker.VERIFIED
                if markers["subtotal"] != TrustMarker.FAILED:
                    markers["subtotal"] = TrustMarker.VERIFIED

    if invoice.subtotal is not None and invoice.tax is not None and invoice.total is not None:
        expected_total = round(invoice.subtotal + invoice.tax, 2)
        if abs(expected_total - invoice.total) > tol:
            issues.append(
                ValidationIssue(
                    field="total",
                    message=(
                        f"Subtotal ({invoice.subtotal:.2f}) + tax ({invoice.tax:.2f}) = "
                        f"{expected_total:.2f}, which does not match total ({invoice.total:.2f})."
                    ),
                )
            )
            markers["total"] = TrustMarker.FAILED
            markers["subtotal"] = TrustMarker.FAILED
            markers["tax"] = TrustMarker.FAILED
        else:
            if markers["subtotal"] != TrustMarker.FAILED:
                markers["subtotal"] = TrustMarker.VERIFIED
            if markers["tax"] != TrustMarker.FAILED:
                markers["tax"] = TrustMarker.VERIFIED
            if total_ok and markers["total"] != TrustMarker.FAILED:
                markers["total"] = TrustMarker.VERIFIED

    return issues, markers


def decide_status(
    extraction: ExtractionOutcome,
    duplicate_match: Optional[DuplicateMatch] = None,
    today: Optional[date] = None,
) -> TriageResult:
    """Compute final triage status deterministically.

    Fail-closed: any extraction error, missing required field, or validation failure
    never returns SAFE. Exact or normalised duplicates return BLOCK.
    """
    # Exact file hash duplicate blocks even if extraction failed
    if duplicate_match and duplicate_match.kind == "exact_hash":
        markers = {f: TrustMarker.UNCHECKED for f in TOP_LEVEL_FIELDS}
        return TriageResult(
            status=TriageStatus.BLOCK,
            issues=[ValidationIssue(field="document", message=duplicate_match.reason)],
            trust_markers=markers,
            duplicate_match=duplicate_match,
        )

    # Fail closed on extraction error / timeout / malformed output
    if not extraction.ok or extraction.invoice is None:
        markers = {f: TrustMarker.UNCHECKED for f in TOP_LEVEL_FIELDS}
        return TriageResult(
            status=TriageStatus.NEEDS_REVIEW,
            issues=[
                ValidationIssue(
                    field="document",
                    message=extraction.error or "Extraction failed; manual review required.",
                )
            ],
            trust_markers=markers,
            duplicate_match=duplicate_match,
        )

    issues, markers = validate_invoice(extraction.invoice, today=today)

    # Normalised vendor + invoice number duplicate -> BLOCK
    if duplicate_match and duplicate_match.kind == "normalised_id":
        issues.insert(
            0, ValidationIssue(field="invoice_number", message=duplicate_match.reason)
        )
        markers["vendor"] = TrustMarker.FAILED
        markers["invoice_number"] = TrustMarker.FAILED
        return TriageResult(
            status=TriageStatus.BLOCK,
            issues=issues,
            trust_markers=markers,
            duplicate_match=duplicate_match,
        )

    # Fuzzy near-duplicate -> NEEDS REVIEW ("possible re-issue")
    if duplicate_match and duplicate_match.kind == "near_duplicate":
        issues.insert(0, ValidationIssue(field="vendor", message=duplicate_match.reason))
        markers["vendor"] = TrustMarker.FAILED

    status = TriageStatus.NEEDS_REVIEW if issues else TriageStatus.SAFE
    return TriageResult(
        status=status,
        issues=issues,
        trust_markers=markers,
        duplicate_match=duplicate_match,
    )
