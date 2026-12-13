"""Deterministic duplicate and near-duplicate detection for invoices."""

from datetime import date
from difflib import SequenceMatcher
import hashlib
import re
from typing import Iterable, Mapping, Optional

from src.config import settings
from src.schemas import DuplicateMatch, ExtractedInvoice

VENDOR_SUFFIXES = (
    "limited",
    "ltd",
    "plc",
    "inc",
    "incorporated",
    "llp",
    "llc",
    "corp",
    "corporation",
    "co",
)


def compute_file_hash(file_bytes: bytes) -> str:
    """Return SHA-256 hex digest of raw uploaded file bytes."""
    return hashlib.sha256(file_bytes).hexdigest()


def normalise_vendor(vendor: Optional[str]) -> str:
    """Normalise vendor name for comparison (lowercase, no punctuation/suffixes)."""
    if not vendor:
        return ""
    text = vendor.lower().strip()
    # Replace punctuation with spaces so word boundaries are preserved
    text = re.sub(r"[^\w\s]", " ", text)
    words = text.split()
    while words and words[-1] in VENDOR_SUFFIXES:
        words.pop()
    return " ".join(words)


def normalise_vendor_key(vendor: Optional[str]) -> str:
    """Compact vendor key with spaces removed for exact normalised matching."""
    return normalise_vendor(vendor).replace(" ", "")


def normalise_invoice_number(invoice_number: Optional[str]) -> str:
    """Normalise invoice number: lowercase, strip prefixes (INV/NO/#), punctuation, and leading zeros."""
    if not invoice_number:
        return ""
    text = invoice_number.lower().strip()
    # Strip common prefixes repeatedly in case of e.g. "INV #00123"
    while True:
        updated = re.sub(r"^(invoice|inv|no|#)[:\-\s#.]*", "", text).strip()
        if updated == text:
            break
        text = updated
    # Remove remaining spaces and punctuation
    text = re.sub(r"[^a-z0-9]", "", text)
    if not text:
        return ""
    # Strip leading zeros, keeping "0" if the number was all zeros
    return text.lstrip("0") or "0"


def _parse_iso_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def _format_match_reason(prefix: str, rec: Mapping) -> str:
    when = rec.get("processed_at") or "unknown date"
    who = rec.get("decided_by") or "unrecorded clerk"
    decision = rec.get("decision") or "processed"
    inv_no = rec.get("invoice_number") or "N/A"
    vendor = rec.get("vendor") or "Unknown vendor"
    return (
        f"{prefix} Matches invoice #{rec.get('id')} ({vendor}, {inv_no}), "
        f"{decision} on {when} by {who}."
    )


def check_duplicates(
    file_hash: str,
    invoice: Optional[ExtractedInvoice],
    existing_records: Iterable[Mapping],
) -> Optional[DuplicateMatch]:
    """Check for exact file hash, normalised vendor+invoice_number, or fuzzy near-duplicate."""
    records = list(existing_records)

    # 1. Exact SHA-256 file hash match -> BLOCK
    for rec in records:
        if rec.get("file_hash") and rec["file_hash"] == file_hash:
            return DuplicateMatch(
                kind="exact_hash",
                matched_invoice_id=rec["id"],
                matched_vendor=rec.get("vendor"),
                matched_invoice_number=rec.get("invoice_number"),
                matched_total=rec.get("total"),
                matched_invoice_date=rec.get("invoice_date"),
                processed_at=rec.get("processed_at", ""),
                decision=rec.get("decision"),
                decided_by=rec.get("decided_by"),
                reason=_format_match_reason("Exact file duplicate (SHA-256 match).", rec),
            )

    if invoice is None:
        return None

    norm_vendor_key = normalise_vendor_key(invoice.vendor)
    norm_inv_no = normalise_invoice_number(invoice.invoice_number)

    # 2. Normalised vendor + invoice number match -> BLOCK
    if norm_vendor_key and norm_inv_no:
        for rec in records:
            rec_v_key = rec.get("normalised_vendor") or normalise_vendor_key(rec.get("vendor"))
            rec_inv_no = rec.get("normalised_invoice_number") or normalise_invoice_number(
                rec.get("invoice_number")
            )
            if rec_v_key == norm_vendor_key and rec_inv_no == norm_inv_no:
                return DuplicateMatch(
                    kind="normalised_id",
                    matched_invoice_id=rec["id"],
                    matched_vendor=rec.get("vendor"),
                    matched_invoice_number=rec.get("invoice_number"),
                    matched_total=rec.get("total"),
                    matched_invoice_date=rec.get("invoice_date"),
                    processed_at=rec.get("processed_at", ""),
                    decision=rec.get("decision"),
                    decided_by=rec.get("decided_by"),
                    reason=_format_match_reason(
                        "Duplicate vendor and normalised invoice number.", rec
                    ),
                )

    # 3. Fuzzy near-duplicate: similar vendor + same total + date within 14 days -> NEEDS REVIEW
    norm_vendor_words = normalise_vendor(invoice.vendor)
    inv_date = _parse_iso_date(invoice.invoice_date)
    if norm_vendor_words and invoice.total is not None and inv_date is not None:
        for rec in records:
            rec_vendor_words = normalise_vendor(rec.get("vendor"))
            rec_total = rec.get("total")
            rec_date = _parse_iso_date(rec.get("invoice_date"))
            if not rec_vendor_words or rec_total is None or rec_date is None:
                continue

            similarity = SequenceMatcher(None, norm_vendor_words, rec_vendor_words).ratio()
            same_total = abs(invoice.total - rec_total) <= settings.arithmetic_tolerance
            days_apart = abs((inv_date - rec_date).days)

            if (
                similarity >= settings.fuzzy_vendor_threshold
                and same_total
                and days_apart <= settings.near_duplicate_days
            ):
                return DuplicateMatch(
                    kind="near_duplicate",
                    matched_invoice_id=rec["id"],
                    matched_vendor=rec.get("vendor"),
                    matched_invoice_number=rec.get("invoice_number"),
                    matched_total=rec_total,
                    matched_invoice_date=rec.get("invoice_date"),
                    processed_at=rec.get("processed_at", ""),
                    decision=rec.get("decision"),
                    decided_by=rec.get("decided_by"),
                    reason=_format_match_reason(
                        f"Possible re-issue: similar vendor ({similarity:.0%} match), "
                        f"same total, and invoice date {days_apart} day(s) apart.",
                        rec,
                    ),
                )

    return None
