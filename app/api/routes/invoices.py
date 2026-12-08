"""Invoice API routes: thin HTTP handlers only.

Each handler reads the request, calls one service, maps errors to HTTP
and returns a presenter-shaped payload. Intake orchestration lives in
upload_service, business rules in invoice_service, persistence in
InvoiceRepository, response shaping in invoice_presenter.
"""
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import (get_accounting_gateway, get_db,
                          get_invoice_repository)
from app.config import settings
from app.core.exceptions import AppError
from app.core.interfaces import AccountingGateway
from app.models.invoice import Invoice
from app.repositories.invoice_repository import InvoiceRepository
from app.schemas.invoice import InvoiceUpdate
from app.services import (document_service, invoice_presenter,
                          invoice_service, queue_service, upload_service)

router = APIRouter(tags=["invoices"])


def _get_or_404(repo: InvoiceRepository, invoice_id: int) -> Invoice:
    inv = repo.get(invoice_id)
    if not inv:
        raise HTTPException(404, "Invoice not found")
    return inv


MAX_FILES_PER_UPLOAD = 20


async def _read_capped(f: UploadFile) -> tuple[str, bytes]:
    """Read one upload in chunks, aborting as soon as it exceeds the size
    limit — the whole batch is never resident in memory before any check
    (previously every file was read fully up front)."""
    chunks, total = [], 0
    while chunk := await f.read(1024 * 1024):
        total += len(chunk)
        if total > settings.max_upload_bytes:
            raise HTTPException(
                400, f"{f.filename}: file exceeds {settings.max_upload_bytes} bytes")
        chunks.append(chunk)
    return f.filename, b"".join(chunks)


@router.post("/api/invoices/upload")
async def upload(files: list[UploadFile] = File(...),
                 db: Session = Depends(get_db),
                 repo: InvoiceRepository = Depends(get_invoice_repository)):
    """Save uploads and enqueue them; processing happens in the worker.

    Per-file outcomes: accepted files are queued even when a sibling is
    rejected; the response lists both, and only a batch where EVERY file
    was rejected is an HTTP 400.
    """
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise HTTPException(400, f"Too many files: at most "
                                 f"{MAX_FILES_PER_UPLOAD} per upload")
    uploads = [await _read_capped(f) for f in files]
    created, errors = upload_service.ingest_uploads(db, uploads, repo)
    if not created and errors:
        raise HTTPException(400, errors[0]["error"])
    return {"invoices": [invoice_presenter.summary(i) for i in created],
            "queued": len(created), "errors": errors}


@router.get("/api/invoices")
def list_invoices(skip: int = 0, limit: int = 100, status: str | None = None,
                  repo: InvoiceRepository = Depends(get_invoice_repository)):
    total, items = repo.list_page(skip, limit, registration_status=status)
    return {"total": total,
            "invoices": [invoice_presenter.summary(i) for i in items]}


@router.get("/api/invoices/{invoice_id}")
def get_invoice(invoice_id: int,
                repo: InvoiceRepository = Depends(get_invoice_repository)):
    return invoice_presenter.detail(_get_or_404(repo, invoice_id))


@router.get("/api/invoices/{invoice_id}/preview")
def preview(invoice_id: int,
            repo: InvoiceRepository = Depends(get_invoice_repository)):
    path = document_service.find_original(_get_or_404(repo, invoice_id))
    if path is None:
        raise HTTPException(404, "Original file not found")
    media = "application/pdf" if path.suffix.lower() == ".pdf" else None
    return FileResponse(path, media_type=media)


@router.post("/api/invoices/{invoice_id}/process")
def process(invoice_id: int,
            repo: InvoiceRepository = Depends(get_invoice_repository)):
    inv = _get_or_404(repo, invoice_id)
    out = invoice_presenter.summary(inv)
    out["queue_position"] = queue_service.enqueue(inv.id, force=True)
    return out


@router.put("/api/invoices/{invoice_id}")
def update(invoice_id: int, body: InvoiceUpdate, db: Session = Depends(get_db),
           repo: InvoiceRepository = Depends(get_invoice_repository)):
    try:
        inv = invoice_service.update_invoice(db, _get_or_404(repo, invoice_id), body, repo=repo)
    except AppError as e:
        raise HTTPException(400, e.message)
    return invoice_presenter.summary(inv)


@router.post("/api/invoices/{invoice_id}/validate")
def validate_invoice(invoice_id: int, db: Session = Depends(get_db),
                     repo: InvoiceRepository = Depends(get_invoice_repository),
                     gateway: AccountingGateway = Depends(get_accounting_gateway)):
    try:
        inv = invoice_service.run_validation(db, _get_or_404(repo, invoice_id),
                                             gateway, repo=repo)
    except AppError as e:
        raise HTTPException(400, e.message)
    return invoice_presenter.summary(inv)


@router.post("/api/invoices/{invoice_id}/approve")
def approve(invoice_id: int, db: Session = Depends(get_db),
            repo: InvoiceRepository = Depends(get_invoice_repository),
            gateway: AccountingGateway = Depends(get_accounting_gateway)):
    try:
        inv = invoice_service.approve(db, _get_or_404(repo, invoice_id),
                                      gateway, repo=repo)
    except AppError as e:
        raise HTTPException(400, e.message)
    return invoice_presenter.summary(inv)


@router.post("/api/invoices/{invoice_id}/register")
def register(invoice_id: int, db: Session = Depends(get_db),
             repo: InvoiceRepository = Depends(get_invoice_repository),
             gateway: AccountingGateway = Depends(get_accounting_gateway)):
    try:
        inv = invoice_service.register(db, _get_or_404(repo, invoice_id),
                                       gateway, repo=repo)
    except AppError as e:
        raise HTTPException(400, e.message)
    return invoice_presenter.summary(inv)
