"""Dashboard statistics and queue depth (read-only reporting routes)."""
from fastapi import APIRouter, Depends

from app.api.deps import get_invoice_repository
from app.repositories.invoice_repository import InvoiceRepository
from app.services import queue_service

router = APIRouter(tags=["dashboard"])


@router.get("/api/queue")
def queue_status():
    return {"pending": queue_service.pending_count()}


@router.get("/api/dashboard/stats")
def stats(repo: InvoiceRepository = Depends(get_invoice_repository)):
    return repo.stats_counts()
