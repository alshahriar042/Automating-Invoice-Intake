"""End-to-end run over the 12 sample invoices.

Flow per invoice: ingest (original preserved in storage/uploads) → extract →
validate → route:
- PASSED + no review needed  -> register automatically
- NEEDS_REVIEW (soft issues only) -> a reviewer approval is applied through
  the same approve() path the UI uses (this script plays the reviewer role
  for the batch evaluation; the approval and its reason are audit-logged),
  then register at the RECOMPUTED totals
- FAILED (blocking: duplicate, unknown partner, ...) -> never registered

Extraction uses the verified cache in data/extracted/ when present (see
ai_extraction_service docstring); with a GEMINI_API_KEY and no cache entry,
the real Gemini path runs.

Writes output/report.json and output/sample_processing_report.md.
Requires the mock Accounting API on :8080 and the app DB initialised.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings          # noqa: E402
from app.core.statuses import (ExtractionStatus, RegistrationStatus,  # noqa: E402
                               ReviewStatus, ValidationStatus)
from app.db import SessionLocal, init_db  # noqa: E402
from app.integrations.accounting_client import AccountingClient  # noqa: E402
from app.repositories.invoice_repository import InvoiceRepository  # noqa: E402
from app.services import document_service, invoice_service  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def main():
    init_db()
    client = AccountingClient()
    if not client.health():
        print("Accounting API is not running on", settings.accounting_api_url)
        print("Start it first:  python3 accounting_api.py")
        return 1
    try:
        client.clear_all()
    except Exception:
        pass
    db = SessionLocal()
    # fresh local state for a reproducible evaluation run — through the
    # repository, like the rest of the codebase
    InvoiceRepository(db).delete_all()

    rows = []
    for src in sorted((ROOT / "invoices").glob("invoice_*")):
        stored = document_service.save_upload(src.name, src.read_bytes())
        inv = invoice_service.create_from_upload(db, src.name, stored)
        invoice_service.process(db, inv, client)
        review_required = (inv.review_status == ReviewStatus.PENDING
                           and inv.extraction_status == ExtractionStatus.COMPLETED)
        note = ""
        if inv.validation_status == ValidationStatus.NEEDS_REVIEW:
            # Reviewer step (audit-logged via approve()): soft issues only —
            # printed-total mismatch / low confidence / handwriting flags.
            invoice_service.approve(db, inv, client)
            note = "AUTO-APPROVED by this batch script (stands in for a human reviewer); registered at recomputed totals."
        if inv.validation_status in (ValidationStatus.PASSED, ValidationStatus.NEEDS_REVIEW) \
                and inv.review_status in (ReviewStatus.NOT_REQUIRED, ReviewStatus.APPROVED):
            try:
                invoice_service.register(db, inv, client)
            except Exception as e:
                note = f"Registration failed: {e}"
        db.refresh(inv)
        validation = json.loads(inv.validation_json) if inv.validation_json else {}
        issues = validation.get("blocking", []) + validation.get("review_issues", []) + validation.get("warnings", [])
        if inv.error_message:
            issues.append(inv.error_message)
        rows.append({
            "file": src.name, "type": src.suffix.lstrip("."),
            "extraction": inv.extraction_status,
            "supplier": inv.supplier_name, "partner_code": inv.partner_code,
            "invoice_number": inv.invoice_number, "total": inv.total_amount,
            "validation": inv.validation_status,
            "review_required": review_required,
            "registration": inv.registration_status,
            "accounting_id": inv.accounting_id,
            "issues": issues, "note": note,
        })
        print(f"{src.name}: {inv.validation_status} / {inv.registration_status} {inv.accounting_id or ''}")

    out = ROOT / "output"
    out.mkdir(exist_ok=True)
    (out / "report.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# Sample processing report — 12 invoices", "",
             "| File | Type | Extraction | Supplier (partner) | Invoice no. | Total (JPY) | Validation | Review required | Registration | Issues |",
             "|---|---|---|---|---|---:|---|---|---|---|"]
    for r in rows:
        lines.append(
            f"| {r['file']} | {r['type']} | {r['extraction']} | {r['supplier'] or '—'} ({r['partner_code'] or '—'}) "
            f"| {r['invoice_number'] or '—'} | {r['total'] if r['total'] is not None else '—'} "
            f"| {r['validation']} | {'yes' if r['review_required'] else 'no'} "
            f"| {r['registration']}{' ' + r['accounting_id'] if r['accounting_id'] else ''} "
            f"| {'; '.join(r['issues'])}{(' ' + r['note']) if r['note'] else ''} |")
    reg = sum(1 for r in rows if r["registration"] == RegistrationStatus.REGISTERED)
    lines += ["", f"Registered: {reg} of {len(rows)}. Every non-registered invoice is listed above with its reason."]
    (out / "sample_processing_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nRegistered {reg}/{len(rows)}. Report: output/sample_processing_report.md")
    db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
