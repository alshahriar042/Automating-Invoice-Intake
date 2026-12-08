"""Presentation helpers for invoice pages and API responses.

Turns persisted invoices into exactly what the UI renders: the list
page's failure annotation and summary counters, the API detail payload
(record + lines + logs), and the review page's parsed validation and
file-type flag. Kept out of the route handlers so they only fetch,
call and render.
"""
import json

from app.core.statuses import (ExtractionStatus, RegistrationStatus,
                               ReviewStatus, ValidationStatus)
from app.models.invoice import Invoice
from app.schemas.invoice import InvoiceOut


def annotate_failure(invoice: Invoice) -> Invoice:
    """Attach is_failed / fail_reason / fail_details to an invoice."""
    invoice.is_failed = (
        invoice.extraction_status == ExtractionStatus.FAILED
        or invoice.validation_status == ValidationStatus.FAILED
        or invoice.registration_status == RegistrationStatus.FAILED)
    invoice.fail_reason = None
    invoice.fail_details = []
    if invoice.is_failed:
        if invoice.error_message:
            invoice.fail_reason = invoice.error_message
        if invoice.validation_json:
            try:
                parsed = json.loads(invoice.validation_json)
                invoice.fail_details = ((parsed.get("blocking") or [])
                                        + (parsed.get("review_issues") or []))
            except ValueError:
                pass
        if not invoice.fail_reason and invoice.fail_details:
            invoice.fail_reason = invoice.fail_details[0]
        if not invoice.fail_reason:
            invoice.fail_reason = "Failed — open the Review page for details."
    return invoice


def detail(invoice: Invoice) -> dict:
    """API detail payload: the invoice record plus its lines and logs."""
    out = InvoiceOut.model_validate(invoice).model_dump()
    out["lines"] = [{"description": l.description, "quantity": l.quantity,
                     "unit": l.unit, "unit_price": l.unit_price,
                     "amount": l.amount, "tax_code": l.tax_code}
                    for l in invoice.lines]
    out["logs"] = [{"stage": l.stage, "status": l.status, "message": l.message,
                    "created_at": str(l.created_at)} for l in invoice.logs]
    return out


def summary(invoice: Invoice) -> dict:
    """API list payload: just the invoice record."""
    return InvoiceOut.model_validate(invoice).model_dump()


def parse_validation(invoice: Invoice) -> dict | None:
    """The stored validation report as a dict (None when not validated)."""
    if not invoice or not invoice.validation_json:
        return None
    try:
        return json.loads(invoice.validation_json)
    except ValueError:
        return None


def is_pdf(invoice: Invoice) -> bool:
    """Whether the original document renders with the PDF preview."""
    return bool(invoice) and (invoice.file_type == "pdf"
                              or invoice.original_filename.lower().endswith(".pdf"))


def list_summary(invoices: list[Invoice]) -> dict:
    """Summary counters for the list page (expects annotated invoices)."""
    return {
        "total": len(invoices),
        "registered": sum(1 for i in invoices
                          if i.registration_status == RegistrationStatus.REGISTERED),
        "pending_review": sum(1 for i in invoices
                              if i.review_status == ReviewStatus.PENDING),
        "processing": sum(1 for i in invoices
                          if i.extraction_status in (ExtractionStatus.PENDING,
                                                     ExtractionStatus.PROCESSING)),
        "registering": sum(1 for i in invoices
                           if i.registration_status == RegistrationStatus.REGISTERING),
        "failed": sum(1 for i in invoices if i.is_failed),
    }
