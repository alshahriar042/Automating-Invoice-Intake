"""Accounting panel routes: thin HTTP handlers only.

All panel logic lives in app.services.accounting_panel_service; these
handlers just call it and map errors to HTTP responses.
"""
from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_accounting_gateway, get_invoice_repository
from app.core.exceptions import AccountingError
from app.core.interfaces import AccountingGateway
from app.repositories.invoice_repository import InvoiceRepository
from app.services import accounting_panel_service

router = APIRouter(tags=["accounting"])


@router.get("/api/accounting/overview")
def accounting_overview(gateway: AccountingGateway = Depends(get_accounting_gateway)):
    try:
        return accounting_panel_service.overview(gateway)
    except AccountingError as e:
        return {"api_ok": False, "error": e.message, "records": [], "partners": [],
                "tax_codes": [], "totals": dict(accounting_panel_service.EMPTY_TOTALS)}


@router.post("/api/accounting/clear")
def clear_accounting(repo: InvoiceRepository = Depends(get_invoice_repository),
                     gateway: AccountingGateway = Depends(get_accounting_gateway)):
    try:
        reset = accounting_panel_service.clear_registrations(repo, gateway)
    except AccountingError as e:
        raise HTTPException(502, f"Accounting API clear failed: {e.message}")
    return {"cleared": True, "local_invoices_reset": reset}
