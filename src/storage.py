"""SQLite persistence for processed invoices, duplicate history, and audit log."""

from contextlib import contextmanager
from datetime import datetime, timezone
import sqlite3
from typing import Any, Dict, Iterator, List, Optional

from src.config import settings
from src.duplicates import normalise_invoice_number, normalise_vendor_key
from src.schemas import ExtractedInvoice, TriageStatus


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


class InvoiceStore:
    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = db_path or settings.db_path
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS invoices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    filename TEXT NOT NULL,
                    file_hash TEXT NOT NULL,
                    vendor TEXT,
                    normalised_vendor TEXT,
                    invoice_number TEXT,
                    normalised_invoice_number TEXT,
                    invoice_date TEXT,
                    due_date TEXT,
                    currency TEXT,
                    subtotal REAL,
                    tax REAL,
                    total REAL,
                    document_type TEXT,
                    status TEXT NOT NULL,
                    decision TEXT NOT NULL DEFAULT 'PENDING',
                    decided_by TEXT,
                    decision_reason TEXT,
                    processed_at TEXT NOT NULL,
                    extracted_json TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    clerk_name TEXT NOT NULL,
                    invoice_id INTEGER NOT NULL,
                    decision TEXT NOT NULL,
                    status_at_time TEXT NOT NULL,
                    reason TEXT,
                    FOREIGN KEY (invoice_id) REFERENCES invoices(id)
                )
                """
            )

    def save_processed_invoice(
        self,
        filename: str,
        file_hash: str,
        invoice: Optional[ExtractedInvoice],
        status: TriageStatus,
    ) -> int:
        """Insert a processed invoice into SQLite and return its new row id."""
        now = _utc_now_iso()
        vendor = invoice.vendor if invoice else None
        inv_no = invoice.invoice_number if invoice else None
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO invoices (
                    filename, file_hash, vendor, normalised_vendor,
                    invoice_number, normalised_invoice_number,
                    invoice_date, due_date, currency, subtotal, tax, total,
                    document_type, status, decision, processed_at, extracted_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?, ?)
                """,
                (
                    filename,
                    file_hash,
                    vendor,
                    normalise_vendor_key(vendor),
                    inv_no,
                    normalise_invoice_number(inv_no),
                    invoice.invoice_date if invoice else None,
                    invoice.due_date if invoice else None,
                    invoice.currency if invoice else None,
                    invoice.subtotal if invoice else None,
                    invoice.tax if invoice else None,
                    invoice.total if invoice else None,
                    invoice.document_type if invoice else None,
                    status.value,
                    now,
                    invoice.model_dump_json() if invoice else None,
                ),
            )
            return int(cursor.lastrowid)

    def update_invoice_fields(
        self,
        invoice_id: int,
        invoice: ExtractedInvoice,
        status: TriageStatus,
    ) -> None:
        """Update extracted fields and status after a clerk edits values and re-validates."""
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE invoices
                SET vendor = ?,
                    normalised_vendor = ?,
                    invoice_number = ?,
                    normalised_invoice_number = ?,
                    invoice_date = ?,
                    due_date = ?,
                    currency = ?,
                    subtotal = ?,
                    tax = ?,
                    total = ?,
                    document_type = ?,
                    status = ?,
                    extracted_json = ?
                WHERE id = ?
                """,
                (
                    invoice.vendor,
                    normalise_vendor_key(invoice.vendor),
                    invoice.invoice_number,
                    normalise_invoice_number(invoice.invoice_number),
                    invoice.invoice_date,
                    invoice.due_date,
                    invoice.currency,
                    invoice.subtotal,
                    invoice.tax,
                    invoice.total,
                    invoice.document_type,
                    status.value,
                    invoice.model_dump_json(),
                    invoice_id,
                ),
            )

    def record_decision(
        self,
        invoice_id: int,
        decision: str,
        clerk_name: str,
        status_at_time: TriageStatus,
        reason: Optional[str] = None,
    ) -> None:
        """Record an Approve or Reject decision on the invoice and append to audit_log."""
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE invoices
                SET decision = ?, decided_by = ?, decision_reason = ?
                WHERE id = ?
                """,
                (decision, clerk_name, reason, invoice_id),
            )
            conn.execute(
                """
                INSERT INTO audit_log (
                    timestamp, clerk_name, invoice_id, decision, status_at_time, reason
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (now, clerk_name, invoice_id, decision, status_at_time.value, reason),
            )

    def list_duplicate_candidates(self) -> List[Dict[str, Any]]:
        """Return non-rejected invoices (APPROVED and PENDING) for duplicate checking."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM invoices WHERE decision != 'REJECTED' ORDER BY id DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def list_all_invoices(self) -> List[Dict[str, Any]]:
        """Return all processed invoices for the History page."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM invoices ORDER BY id DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def list_audit_log(self) -> List[Dict[str, Any]]:
        """Return audit log entries newest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_log ORDER BY id DESC"
            ).fetchall()
            return [dict(r) for r in rows]
