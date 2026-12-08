"""In-process processing queue (single worker thread, FIFO).

Uploads used to be processed inline inside the HTTP request, so the browser
sat on a loading spinner for the whole batch and an impatient second click
created a second batch. Now uploads only save the file + create the record
and enqueue the id; this worker processes invoices strictly one at a time,
in order. Statuses already live on the invoice row (PENDING -> PROCESSING ->
COMPLETED/FAILED), so the UI just polls/refreshes — no extra job table.

Deliberately in-process and in-memory (MVP scope): if the app restarts,
invoices still sitting in PENDING can be re-queued from the review page's
process action; nothing is lost because the record and file are on disk.
"""
import queue
import threading

from app.core.logging import get_logger
from app.core.statuses import ExtractionStatus
from app.db import SessionLocal
from app.repositories.invoice_repository import InvoiceRepository
from app.services import invoice_service

logger = get_logger(__name__)

_q: "queue.Queue[tuple[int, bool]]" = queue.Queue()
_started = False
_lock = threading.Lock()


def start_worker() -> None:
    global _started
    with _lock:
        if _started:
            return
        _started = True
        threading.Thread(target=_run, daemon=True, name="invoice-worker").start()


def enqueue(invoice_id: int, force: bool = False) -> int:
    """Add an invoice to the queue; returns its 1-based position."""
    start_worker()
    _q.put((invoice_id, force))
    return _q.qsize()


def pending_count() -> int:
    return _q.qsize()


def _process_one(invoice_id: int, force: bool) -> None:
    """Process one queued invoice. Never raises: a worker failure must
    not kill the queue — but it is ALWAYS logged, because the failures
    most likely here (DB locks, session errors) happen outside process()'s
    own failure recording and used to vanish without a trace."""
    try:
        db = SessionLocal()
        try:
            inv = InvoiceRepository(db).get(invoice_id)
            if inv is not None and (force or inv.extraction_status in
                                    (ExtractionStatus.PENDING, ExtractionStatus.FAILED)):
                invoice_service.process(db, inv)
        finally:
            db.close()
    except Exception:
        logger.exception("Queue worker failed while processing invoice %s",
                         invoice_id)


def _run() -> None:
    while True:
        invoice_id, force = _q.get()
        try:
            _process_one(invoice_id, force)
        finally:
            _q.task_done()
