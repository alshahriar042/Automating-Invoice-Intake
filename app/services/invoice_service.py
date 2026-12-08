"""Invoice orchestration: upload → extract → validate → review → register.

Every stage writes a processing_logs audit row. Registration is refused
while blocking validation errors remain or review is pending.

Dependencies arrive as parameters (Dependency Inversion): persistence via
InvoiceRepository, the accounting system via the AccountingGateway protocol,
extraction via the ExtractionProvider protocol. The `client`/`extractor`/
`repo` arguments default to the production adapters at these entry points —
the composition edges — so routes, the queue worker and batch scripts can
inject fakes without touching this logic.
"""
import json
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import settings
from app.core.exceptions import AppError, AccountingError
from app.core.interfaces import AccountingGateway, ExtractionProvider
from app.core.logging import get_logger
from app.core.statuses import (ExtractionStatus, RegistrationStatus,
                               ReviewStatus, ValidationStatus)
from app.integrations.accounting_client import AccountingClient
from app.models.invoice import Invoice
from app.repositories.invoice_repository import InvoiceRepository
from app.schemas.extraction import ExtractionResult
from app.services import accounting_service, ai_extraction_service, duplicate_service
from app.services.validation_service import compute_totals, rates_from_api, validate

logger = get_logger(__name__)


def _gateway(client: AccountingGateway | None) -> AccountingGateway:
    """Composition-edge default: the real Accounting API client."""
    return client if client is not None else AccountingClient()


def _repo(db: Session, repo: InvoiceRepository | None) -> InvoiceRepository:
    return repo if repo is not None else InvoiceRepository(db)


def log(db: Session, invoice: Invoice, stage: str, status: str, message: str,
        meta: dict | None = None) -> None:
    """Append one audit-trail row for an invoice (commits immediately)."""
    InvoiceRepository(db).add_log(invoice, stage, status, message, meta)


def create_from_upload(db: Session, original_filename: str, stored_path: Path,
                       repo: InvoiceRepository | None = None) -> Invoice:
    """Create the invoice record for a preserved upload and audit it."""
    repo = _repo(db, repo)
    inv = repo.create(original_filename, stored_path)
    repo.add_log(inv, "upload", ExtractionStatus.COMPLETED,
                 f"Original file preserved as {stored_path.name}")
    return inv


def _partners_and_tax(client: AccountingGateway) -> tuple[list[dict], set[str], dict]:
    """Partner master + tax codes + tax RATES, all from the API: the set
    of known codes and the rate table are two views of the same
    GET /tax-codes response, so they can never drift apart (M7)."""
    partners = client.get_partners()
    rows = client.get_tax_codes()
    tax_codes = {t["tax_code"] for t in rows}
    return partners, tax_codes, rates_from_api(rows)


def _resolve_document_path(invoice: Invoice) -> Path:
    # Prefer the original-named file (samples in invoices/) so the verified
    # extraction cache — keyed by original filename — applies; uploaded files
    # keep their original name in original_filename for the same reason.
    alt = Path(__file__).resolve().parent.parent.parent / "invoices" / invoice.original_filename
    stored = settings.upload_dir / invoice.stored_filename
    return alt if alt.exists() else stored


def _apply_extraction(invoice: Invoice, result: ExtractionResult,
                      repo: InvoiceRepository) -> None:
    """Copy a validated extraction result onto the invoice and its lines."""
    invoice.extraction_status = ExtractionStatus.COMPLETED
    invoice.supplier_name = result.supplier_name
    invoice.invoice_number = result.invoice_number
    invoice.issue_date = result.issue_date
    invoice.due_date = result.due_date
    invoice.currency = result.currency
    invoice.subtotal = result.subtotal
    invoice.tax_amount = result.tax_amount
    invoice.total_amount = result.total_amount
    invoice.extraction_confidence = result.critical_confidence()
    invoice.raw_extraction_json = result.model_dump_json()
    repo.replace_lines(invoice, result.lines)
    repo.save()


def process(db: Session, invoice: Invoice, client: AccountingGateway | None = None,
            extractor: ExtractionProvider | None = None,
            repo: InvoiceRepository | None = None) -> Invoice:
    """Extract one invoice, then validate it. Failures are recorded on the
    invoice row and in the audit log, never raised to the caller."""
    repo = _repo(db, repo)
    if invoice.registration_status == RegistrationStatus.REGISTERED:
        # Never re-extract/re-validate a registered invoice: its data now
        # belongs to the accounting system's record.
        repo.add_log(invoice, "extraction", ExtractionStatus.COMPLETED,
                     "Processing skipped: invoice is already REGISTERED.")
        return invoice
    extractor = extractor if extractor is not None else ai_extraction_service.default_chain()
    try:
        invoice.extraction_status = ExtractionStatus.PROCESSING
        repo.save()
    except Exception:
        # This commit sits before process()'s failure recording; if it
        # fails (e.g. SQLite lock) nothing can be written to the row, so
        # log loudly and let the caller (queue worker) log again.
        logger.exception("Could not mark invoice %s as PROCESSING", invoice.id)
        raise
    path = _resolve_document_path(invoice)
    try:
        result = extractor.extract(path, cache_key=Path(invoice.original_filename).stem)
    except Exception as e:
        invoice.extraction_status = ExtractionStatus.FAILED
        # Terminal validation state too: a failed extraction will never be
        # validated, and leaving validation PENDING made the invoice look
        # perpetually "in progress" (list-page auto-refresh loop, M1).
        invoice.validation_status = ValidationStatus.FAILED
        invoice.error_message = str(e)
        repo.save()
        repo.add_log(invoice, "extraction", ExtractionStatus.FAILED, str(e))
        return invoice
    _apply_extraction(invoice, result, repo)
    repo.add_log(invoice, "extraction", ExtractionStatus.COMPLETED,
                 f"Extracted via {result.method}; critical confidence "
                 f"{invoice.extraction_confidence:.2f}",
                 {"method": result.method, "warnings": result.warnings})
    return run_validation(db, invoice, client, repo=repo)


def invoice_as_data(invoice: Invoice) -> dict:
    """Project an invoice (plus its raw extraction) into the plain dict
    the deterministic validation engine consumes."""
    raw = {}
    if invoice.raw_extraction_json:
        try:
            raw = json.loads(invoice.raw_extraction_json)
        except ValueError:
            raw = {}
    data = {
        "supplier_name": invoice.supplier_name,
        "invoice_number": invoice.invoice_number,
        "issue_date": invoice.issue_date,
        "due_date": invoice.due_date,
        "currency": invoice.currency,
        "registration_no": raw.get("registration_no"),
        "subtotal": invoice.subtotal, "tax_amount": invoice.tax_amount,
        "total_amount": invoice.total_amount,
        "lines": [{"description": l.description, "quantity": l.quantity, "unit": l.unit,
                   "unit_price": l.unit_price, "amount": l.amount, "tax_code": l.tax_code}
                  for l in invoice.lines],
        "critical_confidence": invoice.extraction_confidence,
        "handwriting_notes": raw.get("handwriting_notes") or [],
    }
    if invoice.partner_code:  # reviewer-confirmed partner counts as confirmed
        data["_partner_override"] = invoice.partner_code
    return data


def _is_duplicate(db: Session, invoice: Invoice, client: AccountingGateway,
                  partner_code: str, repo: InvoiceRepository) -> bool:
    if not partner_code or invoice.registration_status == RegistrationStatus.REGISTERED:
        return False
    if duplicate_service.is_duplicate(db, client, partner_code,
                                      invoice.invoice_number, exclude_id=invoice.id):
        return True
    # Batch case: an EARLIER upload of the same partner + number is the
    # original; this later copy is the duplicate — even before anything is
    # registered. The earlier one is never flagged.
    return repo.find_earlier_sibling(invoice.id, partner_code,
                                     invoice.invoice_number) is not None


def _ensure_not_registered(invoice: Invoice, action: str) -> None:
    """A REGISTERED invoice is the accounting system's record now: local
    mutation would silently diverge from it, so it is refused outright."""
    if invoice.registration_status == RegistrationStatus.REGISTERED:
        raise AppError(
            f"Invoice is already REGISTERED as {invoice.accounting_id}; "
            f"{action} is refused so the local record cannot diverge from "
            f"the Accounting API.", "ALREADY_REGISTERED")


def run_validation(db: Session, invoice: Invoice, client: AccountingGateway | None = None,
                   repo: InvoiceRepository | None = None) -> Invoice:
    """Run deterministic validation, persist its outcome and audit it."""
    _ensure_not_registered(invoice, "Re-validation")
    client = _gateway(client)
    repo = _repo(db, repo)
    try:
        partners, tax_codes, tax_rates = _partners_and_tax(client)
    except AccountingError as e:
        invoice.validation_status = ValidationStatus.FAILED
        invoice.error_message = f"Accounting API unavailable for validation: {e.message}"
        repo.save()
        repo.add_log(invoice, "validation", ValidationStatus.FAILED, invoice.error_message)
        return invoice
    data = invoice_as_data(invoice)
    # First pass to learn the matched partner, then the duplicate check.
    prelim = validate(data, partners, tax_codes, duplicate=False, tax_rates=tax_rates)
    partner_code = data.get("_partner_override") or prelim.partner_code
    dup = _is_duplicate(db, invoice, client, partner_code, repo)
    result = validate(data, partners, tax_codes, duplicate=dup, tax_rates=tax_rates)
    if data.get("_partner_override"):
        result.partner_code = data["_partner_override"]
        # Lift exactly the partner-matching blocks (tracked structurally
        # on the result) — never by matching human-readable message text.
        result.blocking = [b for b in result.blocking
                           if b not in result.partner_blocking]
        if not result.blocking:
            result.status = (ValidationStatus.NEEDS_REVIEW
                             if (result.review_issues or result.warnings)
                             else ValidationStatus.PASSED)
    invoice.partner_code = result.partner_code or invoice.partner_code
    if result.computed:
        # Keep recomputed totals visible; registration always sends these.
        invoice.corrected_data_json = json.dumps(result.computed, ensure_ascii=False)
    invoice.validation_status = result.status
    invoice.validation_json = json.dumps(result.to_dict(), ensure_ascii=False)
    invoice.review_status = (ReviewStatus.PENDING
                             if result.status in (ValidationStatus.NEEDS_REVIEW,
                                                  ValidationStatus.FAILED)
                             else ReviewStatus.NOT_REQUIRED)
    repo.save()
    repo.add_log(invoice, "validation", result.status,
                 "; ".join(result.blocking + result.review_issues + result.warnings)
                 or "All checks passed",
                 result.to_dict())
    return invoice


def approve(db: Session, invoice: Invoice, client: AccountingGateway | None = None,
            repo: InvoiceRepository | None = None) -> Invoice:
    """Record a human approval; registration will use recomputed totals.

    Lifecycle guard: approval is a decision ABOUT a validation outcome, so
    it requires one — approving a never-validated invoice is refused (it
    used to succeed and overwrite the totals with recomputed zeros).
    """
    _ensure_not_registered(invoice, "Approval")
    repo = _repo(db, repo)
    if invoice.validation_status == ValidationStatus.FAILED:
        raise AppError("Invoice has blocking validation errors and cannot be approved.",
                       "VALIDATION_BLOCKED")
    if invoice.validation_status not in (ValidationStatus.PASSED,
                                         ValidationStatus.NEEDS_REVIEW):
        raise AppError(
            f"Invoice has not been validated yet (validation status: "
            f"{invoice.validation_status}); run validation before approval.",
            "VALIDATION_REQUIRED")
    invoice.review_status = ReviewStatus.APPROVED
    # Approving a printed-total mismatch means: register the RECOMPUTED totals
    # (recomputed fresh from the current, possibly corrected, lines), using
    # the API's published tax rates when a gateway is available.
    rates = None
    if client is not None:
        try:
            rates = rates_from_api(client.get_tax_codes())
        except AccountingError:
            rates = None
    computed = compute_totals([{"amount": l.amount, "tax_code": l.tax_code}
                               for l in invoice.lines], rates)
    invoice.subtotal = computed["subtotal"]
    invoice.tax_amount = computed["tax_amount"]
    invoice.total_amount = computed["total_amount"]
    invoice.corrected_data_json = json.dumps(computed, ensure_ascii=False)
    repo.save()
    repo.add_log(invoice, "review", ReviewStatus.APPROVED,
                 "Reviewer approved; recomputed totals accepted for registration.")
    return invoice


def update_invoice(db: Session, invoice: Invoice, update,
                   repo: InvoiceRepository | None = None) -> Invoice:
    """Apply a reviewer's corrections and audit what changed."""
    _ensure_not_registered(invoice, "Correction")
    repo = _repo(db, repo)
    before = invoice_as_data(invoice)
    for field in ("supplier_name", "partner_code", "invoice_number", "issue_date", "due_date"):
        val = getattr(update, field)
        if val is not None:
            setattr(invoice, field, val)
    if update.lines is not None:
        repo.replace_lines(invoice, update.lines, default_unit=False)
    invoice.corrected_data_json = json.dumps(invoice_as_data(invoice), ensure_ascii=False)
    repo.save()
    repo.add_log(invoice, "review", "CORRECTED", "Human correction saved.",
                 {"before_totals": {k: before.get(k)
                                    for k in ("subtotal", "tax_amount", "total_amount")}})
    return invoice


def recover_stale_registrations(db: Session,
                                repo: InvoiceRepository | None = None) -> int:
    """Reset invoices stranded in REGISTERING by a crash mid-registration.

    At startup no registration can legitimately be in flight (single
    process), so every REGISTERING row is stale. Resetting to
    NOT_REGISTERED makes the invoice registrable again; if the crashed
    attempt did reach the API, register()'s pre-check adopts that record
    instead of double-posting. Returns how many were reset.
    """
    repo = _repo(db, repo)
    reset = 0
    for inv in repo.find_registering():
        inv.registration_status = RegistrationStatus.NOT_REGISTERED
        repo.save()
        repo.add_log(inv, "registration", "RECOVERED",
                     "Stale REGISTERING state reset at startup; the "
                     "interrupted attempt's API record, if any, will be "
                     "adopted on the next registration.")
        reset += 1
    return reset


def _adopt_existing(db: Session, invoice: Invoice, existing: dict,
                    repo: InvoiceRepository) -> Invoice:
    """Mark the invoice REGISTERED with a record the API already holds."""
    invoice.registration_status = RegistrationStatus.REGISTERED
    invoice.accounting_id = existing["accounting_id"]
    invoice.error_message = None
    repo.save()
    repo.add_log(invoice, "registration", RegistrationStatus.REGISTERED,
                 f"Accounting API already held this invoice as "
                 f"{existing['accounting_id']}; adopted existing record "
                 f"instead of marking failed.")
    return invoice


def _fail_registration(db: Session, invoice: Invoice, message: str,
                       repo: InvoiceRepository) -> None:
    invoice.registration_status = RegistrationStatus.FAILED
    invoice.error_message = message
    repo.save()
    repo.add_log(invoice, "registration", RegistrationStatus.FAILED, message)


def register(db: Session, invoice: Invoice, client: AccountingGateway | None = None,
             repo: InvoiceRepository | None = None) -> Invoice:
    """Register an invoice with the accounting system, guarding against
    duplicates, pending review and double-registration races."""
    client = _gateway(client)
    repo = _repo(db, repo)
    if invoice.registration_status == RegistrationStatus.REGISTERED:
        return invoice
    if invoice.validation_status == ValidationStatus.FAILED:
        raise AppError("Blocking validation errors remain; registration refused.",
                       "VALIDATION_BLOCKED")
    if invoice.review_status == ReviewStatus.PENDING:
        raise AppError("Human review is pending; registration refused.", "REVIEW_PENDING")
    if (invoice.validation_status != ValidationStatus.PASSED
            and invoice.review_status != ReviewStatus.APPROVED):
        run_validation(db, invoice, client, repo=repo)
        if invoice.validation_status != ValidationStatus.PASSED:
            raise AppError("Invoice does not pass validation; registration refused.",
                           "VALIDATION_BLOCKED")
    # Adoption guard: an existing API record may be adopted ONLY when it is
    # this invoice's own earlier attempt (it has an accounting_id or a
    # registration log). A different upload of the same invoice number that
    # was never attempted is a true duplicate copy — block it, never adopt.
    existing = client.find_registration(invoice.partner_code, invoice.invoice_number)
    if existing:
        # REGISTERING counts as a prior attempt: it is only ever set by
        # register() itself immediately before the API POST, so an invoice
        # found in that state after a crash is looking at its OWN record —
        # never at another upload's (M2).
        prior_attempt = (invoice.accounting_id is not None
                         or invoice.registration_status == RegistrationStatus.REGISTERING
                         or any(entry.stage == "registration" for entry in invoice.logs))
        if not prior_attempt:
            invoice.validation_status = ValidationStatus.FAILED
            invoice.error_message = (
                f"DUPLICATE_INVOICE: this invoice number is already registered "
                f"as {existing['accounting_id']} (from another upload).")
            repo.save()
            repo.add_log(invoice, "registration", RegistrationStatus.FAILED,
                         invoice.error_message)
            raise AppError(invoice.error_message, "DUPLICATE_INVOICE")
    invoice.registration_status = RegistrationStatus.REGISTERING
    repo.save()
    try:
        result = accounting_service.register(invoice, client)
    except AccountingError as e:
        if e.code == "DUPLICATE_INVOICE":
            # A duplicate error for THIS invoice usually means its own
            # earlier/concurrent attempt actually landed (double click,
            # retry after a lost response). If the API record matches this
            # invoice, adopt it — the invoice IS registered, not failed.
            existing = client.find_registration(invoice.partner_code,
                                                invoice.invoice_number)
            if existing:
                return _adopt_existing(db, invoice, existing, repo)
        _fail_registration(db, invoice, f"{e.code}: {e.message}", repo)
        raise
    invoice.registration_status = RegistrationStatus.REGISTERED
    invoice.accounting_id = result["accounting_id"]
    invoice.error_message = None
    repo.save()
    repo.add_log(invoice, "registration", RegistrationStatus.REGISTERED,
                 f"Accounting API confirmed registration: {result['accounting_id']}"
                 + (" (already registered; adopted existing record)"
                    if result.get("already_registered") else ""))
    return invoice
