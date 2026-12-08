"""Registration service.
Sends RECOMPUTED totals (never the printed ones). Never claims success unless
the API confirms it; stores the returned accounting_id. After an uncertain
timeout, checks the API for an existing registration before any retry."""
import json

from app.core.exceptions import AccountingError
from app.core.interfaces import AccountingGateway
from app.integrations.accounting_client import AccountingClient
from app.models.invoice import Invoice
from app.services.validation_service import compute_totals, rates_from_api


def build_payload(invoice: Invoice, rates: dict[str, float] | None = None) -> dict:
    lines = [{"description": l.description, "quantity": l.quantity, "unit": l.unit,
              "unit_price": l.unit_price, "amount": l.amount, "tax_code": l.tax_code}
             for l in invoice.lines]
    totals = compute_totals([{"amount": l["amount"], "tax_code": l["tax_code"]}
                             for l in lines], rates)
    return {"partner_code": invoice.partner_code, "invoice_number": invoice.invoice_number,
            "issue_date": invoice.issue_date, "due_date": invoice.due_date,
            "currency": "JPY", "lines": lines, **totals}


def register(invoice: Invoice, client: AccountingGateway | None = None,
             rates: dict[str, float] | None = None) -> dict:
    """Register via the gateway; the default client is constructed only
    here, at this composition edge, when no gateway was injected."""
    client = client if client is not None else AccountingClient()
    if rates is None:
        # Tax rates come from the API itself (GET /tax-codes), so a code
        # the API publishes later is taxed correctly in the payload; the
        # hardcoded table is only the offline fallback inside rates_from_api.
        try:
            rates = rates_from_api(client.get_tax_codes())
        except AccountingError:
            rates = None
    # Pre-check: if the API already holds it (e.g. an earlier attempt timed
    # out after succeeding), adopt that record instead of double-posting.
    existing = client.find_registration(invoice.partner_code, invoice.invoice_number)
    if existing:
        return {"accounting_id": existing["accounting_id"], "already_registered": True}
    payload = build_payload(invoice, rates)
    try:
        data = client.register_invoice(payload)
    except AccountingError as e:
        if e.code == "TIMEOUT":
            # Uncertain outcome: check before declaring failure/retrying.
            existing = client.find_registration(invoice.partner_code, invoice.invoice_number)
            if existing:
                return {"accounting_id": existing["accounting_id"], "already_registered": True}
        raise
    return {"accounting_id": data["accounting_id"], "already_registered": False,
            "payload": json.dumps(payload, ensure_ascii=False)}
