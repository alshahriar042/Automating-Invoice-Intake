"""Abstractions the business logic depends on (Dependency Inversion).

Services receive these protocols as parameters; concrete adapters are
constructed only as injectable defaults at the composition edges
(app/api/deps.py for HTTP, service entry points, scripts for batch runs).
Business logic itself never depends on a concrete adapter class.
"""
from pathlib import Path
from typing import Protocol, runtime_checkable

from app.schemas.extraction import ExtractionResult


@runtime_checkable
class AccountingGateway(Protocol):
    """Everything the app needs from the accounting system.

    Implemented by app.integrations.accounting_client.AccountingClient.
    Records are plain dicts in the Accounting API's own shape.
    """

    def health(self) -> dict:
        """Return the API health payload, or {} when unreachable."""
        ...

    def get_partners(self) -> list[dict]:
        """Return the partner master: [{partner_code, name, aliases, registration_no}]."""
        ...

    def get_tax_codes(self) -> list[dict]:
        """Return [{tax_code, rate, label}] as published by the API."""
        ...

    def list_invoices(self) -> list[dict]:
        """Return all invoices currently registered in the accounting system."""
        ...

    def find_registration(self, partner_code: str, invoice_number: str) -> dict | None:
        """Return the registered record for (partner_code, invoice_number), or None."""
        ...

    def register_invoice(self, payload: dict) -> dict:
        """POST an invoice payload; return the API's confirmation record."""
        ...

    def clear_all(self) -> dict:
        """Delete every registered invoice (demo reset)."""
        ...


@runtime_checkable
class ExtractionProvider(Protocol):
    """Turns one document file into a validated ExtractionResult.

    The composed implementation is an ordered provider chain
    (see app.services.ai_extraction_service): the verified cache first,
    then the Gemini provider. Callers only ever see this protocol.
    """

    def extract(self, path: Path, cache_key: str | None = None) -> ExtractionResult:
        """Extract `path`; `cache_key` names the document for cache lookup.

        Raises ExtractionError when no provider can extract the document.
        """
        ...
