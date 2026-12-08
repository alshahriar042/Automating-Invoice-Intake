"""Duplicate detection.

Duplicate key = partner_code + invoice_number. Checked against (a) the local
database (via InvoiceRepository) and (b) the accounting API's registered
list (via the AccountingGateway protocol). The API's 409 is a final
safeguard, not the control.
"""
from sqlalchemy.orm import Session

from app.core.interfaces import AccountingGateway
from app.repositories.invoice_repository import InvoiceRepository


def is_duplicate_local(db: Session, partner_code: str, invoice_number: str,
                       exclude_id: int | None = None) -> bool:
    """True when a *different* local invoice with this key is REGISTERED."""
    if not partner_code or not invoice_number:
        return False
    repo = InvoiceRepository(db)
    return repo.find_registered_match(partner_code, invoice_number, exclude_id) is not None


def is_duplicate_remote(client: AccountingGateway, partner_code: str,
                        invoice_number: str) -> bool:
    """True when the accounting system already holds this key."""
    if not partner_code or not invoice_number:
        return False
    return client.find_registration(partner_code, invoice_number) is not None


def is_duplicate(db: Session, client: AccountingGateway, partner_code: str,
                 invoice_number: str, exclude_id: int | None = None) -> bool:
    """Local check first, then the remote check (best-effort)."""
    if is_duplicate_local(db, partner_code, invoice_number, exclude_id):
        return True
    try:
        return is_duplicate_remote(client, partner_code, invoice_number)
    except Exception:
        return False  # remote check best-effort; local check already ran
