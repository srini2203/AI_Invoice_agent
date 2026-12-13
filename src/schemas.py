"""Strict Pydantic schemas for extracted invoice data and deterministic triage results."""

from enum import Enum
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field


class TriageStatus(str, Enum):
    SAFE = "SAFE"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    BLOCK = "BLOCK"


class TrustMarker(str, Enum):
    VERIFIED = "verified"
    UNCHECKED = "unchecked"
    FAILED = "failed"


class LineItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    description: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    line_total: Optional[float] = None


class SourceSnippets(BaseModel):
    """Short verbatim text snippet from the document supporting each extracted field."""

    model_config = ConfigDict(extra="ignore")

    vendor: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    due_date: Optional[str] = None
    currency: Optional[str] = None
    line_items: Optional[str] = None
    subtotal: Optional[str] = None
    tax: Optional[str] = None
    total: Optional[str] = None
    document_type: Optional[str] = None


class ExtractedInvoice(BaseModel):
    """Structured data extracted by the LLM. Contains NO status or approval fields."""

    model_config = ConfigDict(extra="ignore")

    vendor: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None  # Expected ISO YYYY-MM-DD
    due_date: Optional[str] = None      # Expected ISO YYYY-MM-DD
    currency: Optional[str] = None      # 3-letter ISO code e.g. GBP, USD, EUR
    line_items: List[LineItem] = Field(default_factory=list)
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None
    document_type: Optional[Literal["invoice", "credit_note"]] = None
    source_snippets: SourceSnippets = Field(default_factory=SourceSnippets)


class ExtractionOutcome(BaseModel):
    """Wrapper around extraction so errors/timeouts fail closed cleanly."""

    ok: bool
    invoice: Optional[ExtractedInvoice] = None
    error: Optional[str] = None


class ValidationIssue(BaseModel):
    field: str
    message: str


class DuplicateMatch(BaseModel):
    kind: Literal["exact_hash", "normalised_id", "near_duplicate"]
    matched_invoice_id: int
    matched_vendor: Optional[str] = None
    matched_invoice_number: Optional[str] = None
    matched_total: Optional[float] = None
    matched_invoice_date: Optional[str] = None
    processed_at: str
    decision: Optional[str] = None
    decided_by: Optional[str] = None
    reason: str


class TriageResult(BaseModel):
    status: TriageStatus
    issues: List[ValidationIssue] = Field(default_factory=list)
    trust_markers: Dict[str, TrustMarker] = Field(default_factory=dict)
    duplicate_match: Optional[DuplicateMatch] = None
