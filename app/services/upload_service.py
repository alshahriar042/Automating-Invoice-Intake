"""Upload intake orchestration.

One responsibility: turn a batch of uploaded files into preserved files +
invoice records + queue entries. The route only reads the multipart files
and serializes the result; validation of file type/size lives in
document_service, record creation in invoice_service, processing in the
queue worker.
"""
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.invoice import Invoice
from app.repositories.invoice_repository import InvoiceRepository
from app.services import document_service, invoice_service, queue_service


def ingest_uploads(db: Session, uploads: list[tuple[str, bytes]],
                   repo: InvoiceRepository) -> tuple[list[Invoice], list[dict]]:
    """Save + register + enqueue each (filename, bytes) upload, in order.

    Returns (created, errors): a rejected file (unsupported type, empty,
    oversized) is reported per-file in `errors` and does NOT fail the
    batch — files already ingested stay ingested and queued, and the
    caller can tell the user exactly which files were refused and why.
    """
    created: list[Invoice] = []
    errors: list[dict] = []
    for filename, data in uploads:
        try:
            stored = document_service.save_upload(filename, data)
        except AppError as e:
            errors.append({"filename": filename, "error": e.message,
                           "code": e.code})
            continue
        inv = invoice_service.create_from_upload(db, filename, stored, repo=repo)
        queue_service.enqueue(inv.id)
        created.append(inv)
    return created, errors
