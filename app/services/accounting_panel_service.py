"""Accounting panel service: reporting over the Accounting API and the
demo reset. All panel logic lives here — the routes only map HTTP.

The Accounting API is the source of truth for what is registered; the
panel never reads registrations from the local DB.
"""
from app.core.interfaces import AccountingGateway
from app.core.statuses import RegistrationStatus
from app.repositories.invoice_repository import InvoiceRepository
from app.services import invoice_service

EMPTY_TOTALS = {"count": 0, "subtotal": 0, "tax_amount": 0, "total_amount": 0}


def overview(gateway: AccountingGateway) -> dict:
    """Assemble the panel payload from the accounting system itself."""
    health = gateway.health()
    if not health:
        return {"api_ok": False, "records": [], "partners": [], "tax_codes": [],
                "totals": dict(EMPTY_TOTALS)}
    records = gateway.list_invoices()
    totals = {
        "count": len(records),
        "subtotal": sum(r["subtotal"] for r in records),
        "tax_amount": sum(r["tax_amount"] for r in records),
        "total_amount": sum(r["total_amount"] for r in records),
    }
    return {"api_ok": True, "health": health, "records": records,
            "partners": gateway.get_partners(),
            "tax_codes": gateway.get_tax_codes(), "totals": totals}


def clear_registrations(repo: InvoiceRepository, gateway: AccountingGateway) -> int:
    """Demo reset: delete all registrations in the Accounting API and mark
    the matching local invoices back to NOT_REGISTERED so both sides agree.
    Returns how many local invoices were reset. Raises AccountingError if
    the API clear fails (nothing local is touched in that case)."""
    gateway.clear_all()
    # Local side is ONE transaction: mutate every registered invoice,
    # commit once, then write the audit rows. (Previously each invoice
    # committed separately, so a mid-loop failure left some local rows
    # REGISTERED pointing at API records that no longer exist.)
    pending = [(inv, inv.accounting_id) for inv in repo.list_registered()]
    for inv, _old_id in pending:
        inv.accounting_id = None
        inv.registration_status = RegistrationStatus.NOT_REGISTERED
    repo.save()
    for inv, old_id in pending:
        invoice_service.log(repo.session, inv, "registration", "CLEARED",
                            f"Accounting record {old_id} deleted from the "
                            f"Accounting API (panel reset).")
    return len(pending)
