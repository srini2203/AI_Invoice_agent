"""Run all test invoices through the real pipeline and output evaluation metrics.

Stops immediately if GEMINI_API_KEY is missing. Never fabricates results.
"""

from datetime import datetime, timezone
import json
import os
import sys
import tempfile
import time
from typing import Any, Dict, List

from src.config import settings
from src.duplicates import check_duplicates, compute_file_hash
from src.extractor import extract_invoice
from src.schemas import TriageStatus
from src.storage import InvoiceStore
from src.validator import decide_status

TEST_DIR = "test_invoices"
EXPECTED_PATH = os.path.join(TEST_DIR, "expected.json")
VERIFICATION_LOG_PATH = "verification_log.md"

COMPARE_FIELDS = (
    "vendor",
    "invoice_number",
    "invoice_date",
    "due_date",
    "currency",
    "subtotal",
    "tax",
    "total",
    "document_type",
)


def _compare_fields(expected: Dict[str, Any], actual_inv: Any) -> List[str]:
    if actual_inv is None:
        return ["extraction_failed"]
    diffs: List[str] = []
    for field in COMPARE_FIELDS:
        exp_val = expected.get(field)
        act_val = getattr(actual_inv, field, None)
        if isinstance(exp_val, float) and isinstance(act_val, (int, float)):
            if abs(exp_val - float(act_val)) > 0.01:
                diffs.append(f"{field}: expected {exp_val}, got {act_val}")
        elif str(exp_val or "").strip() != str(act_val or "").strip():
            diffs.append(f"{field}: expected {exp_val!r}, got {act_val!r}")
    return diffs


def main() -> int:
    if not settings.gemini_api_key:
        print(
            "ERROR: GEMINI_API_KEY is not set. Add it to .env or your environment "
            "before running evaluate.py. Stopping without faking results.",
            file=sys.stderr,
        )
        return 1

    if not os.path.exists(EXPECTED_PATH):
        print(f"ERROR: {EXPECTED_PATH} not found. Run generate_test_invoices.py first.", file=sys.stderr)
        return 1

    with open(EXPECTED_PATH, "r", encoding="utf-8") as f:
        expected_cases: List[Dict[str, Any]] = json.load(f)

    # Use a fresh temporary SQLite DB for each evaluation run
    tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp_db.close()
    store = InvoiceStore(db_path=tmp_db.name)

    results: List[Dict[str, Any]] = []
    false_safe_count = 0
    false_flag_count = 0
    safe_expected_count = 0
    non_safe_expected_count = 0

    try:
        for idx, case in enumerate(expected_cases):
            if idx > 0:
                time.sleep(2.5)  # Respect free-tier RPM limits
            fname = case["file"]
            fpath = os.path.join(TEST_DIR, fname)
            with open(fpath, "rb") as f:
                file_bytes = f.read()

            file_hash = compute_file_hash(file_bytes)
            outcome = extract_invoice(file_bytes, fname)
            candidates = store.list_duplicate_candidates()
            dup = check_duplicates(file_hash, outcome.invoice, candidates)
            triage = decide_status(outcome, duplicate_match=dup)

            inv_id = store.save_processed_invoice(
                filename=fname,
                file_hash=file_hash,
                invoice=outcome.invoice,
                status=triage.status,
            )
            # Simulate clerk approving SAFE invoices so subsequent duplicate tests match
            if triage.status == TriageStatus.SAFE:
                store.record_decision(
                    invoice_id=inv_id,
                    decision="APPROVED",
                    clerk_name="eval-clerk",
                    status_at_time=triage.status,
                    reason=None,
                )

            exp_status = case["expected_status"]
            act_status = triage.status.value

            if exp_status == "SAFE":
                safe_expected_count += 1
                if act_status != "SAFE":
                    false_flag_count += 1
            else:
                non_safe_expected_count += 1
                if act_status == "SAFE":
                    false_safe_count += 1

            field_errors = _compare_fields(case, outcome.invoice)
            if not outcome.ok and outcome.error:
                field_errors.insert(0, f"error: {outcome.error}")

            results.append({
                "invoice": fname,
                "scenario": case["scenario"],
                "expected_status": exp_status,
                "actual_status": act_status,
                "field_errors": field_errors,
            })

            print(
                f"{fname:<32} | exp={exp_status:<12} | act={act_status:<12} | "
                f"errors={len(field_errors)}"
            )
    finally:
        if os.path.exists(tmp_db.name):
            try:
                os.remove(tmp_db.name)
            except OSError:
                pass

    false_safe_rate = (
        false_safe_count / non_safe_expected_count if non_safe_expected_count else 0.0
    )
    false_flag_rate = (
        false_flag_count / safe_expected_count if safe_expected_count else 0.0
    )

    print("\n=== EVALUATION SUMMARY ===")
    print(f"Total invoices:   {len(results)}")
    print(f"False-safe count: {false_safe_count} (rate: {false_safe_rate:.1%})")
    print(f"False-flag count: {false_flag_count} (rate: {false_flag_rate:.1%})")
    if false_safe_count > 0:
        print("!!! ALERT: FALSE-SAFE COUNT IS ABOVE 0 — A BAD INVOICE WAS MARKED SAFE !!!")

    payload = {
        "model": settings.gemini_model,
        "run_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "total_invoices": len(results),
        "false_safe_count": false_safe_count,
        "false_safe_rate": false_safe_rate,
        "false_flag_count": false_flag_count,
        "false_flag_rate": false_flag_rate,
        "results": results,
    }
    with open(settings.results_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    # Write verification_log.md with TODO in "how it was checked" for manual review
    lines = [
        "# Verification Log",
        "",
        f"Model: `{settings.gemini_model}` | Run at: {payload['run_at']}",
        "",
        "| invoice | scenario | expected status | actual status | what the tool got wrong | how it was checked |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        wrong = "; ".join(r["field_errors"]) if r["field_errors"] else "None"
        lines.append(
            f"| {r['invoice']} | {r['scenario']} | {r['expected_status']} | "
            f"{r['actual_status']} | {wrong} | TODO |"
        )
    with open(VERIFICATION_LOG_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    print(f"\nWrote {settings.results_path} and {VERIFICATION_LOG_PATH}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
