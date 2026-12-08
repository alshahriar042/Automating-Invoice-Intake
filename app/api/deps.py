"""Composition root for the HTTP layer.

FastAPI dependencies that wire the concrete adapters (AccountingClient,
the extraction provider chain, InvoiceRepository) into route handlers.
Routes and page handlers depend on these factories — and through them on
the core protocols — never on adapter constructors.
"""
from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.interfaces import AccountingGateway, ExtractionProvider
from app.db import get_db  # re-exported: the canonical session dependency
from app.integrations.accounting_client import AccountingClient
from app.repositories.invoice_repository import InvoiceRepository
from app.services import ai_extraction_service

__all__ = ["get_db", "get_invoice_repository", "get_accounting_gateway",
           "get_extraction_provider"]


def get_invoice_repository(db: Session = Depends(get_db)) -> InvoiceRepository:
    """One repository per request, bound to the request's session."""
    return InvoiceRepository(db)


def get_accounting_gateway() -> AccountingGateway:
    """The Accounting API adapter, as the gateway protocol."""
    return AccountingClient()


def get_extraction_provider() -> ExtractionProvider:
    """The production extraction chain (verified cache → Gemini)."""
    return ai_extraction_service.default_chain()
