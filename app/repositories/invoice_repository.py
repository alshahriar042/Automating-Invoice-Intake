"""Persistence for invoices, their lines and their audit logs.

The ONLY place in the application that builds ORM queries for invoices
(Repository pattern): services and route handlers state *what* they need,
this class knows *how* it is stored. Constructed per unit of work around a
SQLAlchemy session; commit points mirror the service layer's transactions
(add_log commits immediately, exactly like the audit writes always did).
"""
import json
from pathlib import Path
from typing import Iterable, Protocol

from sqlalchemy.orm import Session

from app.core.statuses import ExtractionStatus, RegistrationStatus, ReviewStatus
from app.models.invoice import Invoice
from app.models.invoice_line import InvoiceLine
from app.models.processing_log import ProcessingLog


class LineData(Protocol):
    """Structural shape shared by ExtractedLine and the API's LineIn schema."""
    description: str
    quantity: int | None
    unit: str
    unit_price: int | None
    amount: int
    tax_code: str


class InvoiceRepository:
    """All invoice/line/log persistence for one database session."""

    def __init__(self, session: Session):
        self.session = session

    # -- reads ---------------------------------------------------------
    def get(self, invoice_id: int) -> Invoice | None:
        """Return one invoice by primary key, or None."""
        return self.session.get(Invoice, invoice_id)

    def list_all(self) -> list[Invoice]:
        """Return every invoice, oldest first."""
        return self.session.query(Invoice).order_by(Invoice.id).all()

    def list_page(self, skip: int = 0, limit: int = 100,
                  registration_status: str | None = None) -> tuple[int, list[Invoice]]:
        """Return (total, page) for the API list endpoint."""
        query = self.session.query(Invoice)
        if registration_status:
            query = query.filter(Invoice.registration_status == registration_status)
        total = query.count()
        items = query.order_by(Invoice.id).offset(skip).limit(limit).all()
        return total, items

    def list_registered(self) -> list[Invoice]:
        """Return invoices currently marked REGISTERED."""
        return (self.session.query(Invoice)
                .filter(Invoice.registration_status == RegistrationStatus.REGISTERED)
                .all())

    def find_registering(self) -> list[Invoice]:
        """Return invoices stuck in the transient REGISTERING state."""
        return (self.session.query(Invoice)
                .filter(Invoice.registration_status == RegistrationStatus.REGISTERING)
                .all())

    def find_registered_match(self, partner_code: str, invoice_number: str,
                              exclude_id: int | None = None) -> Invoice | None:
        """Return a REGISTERED invoice with this duplicate key, or None."""
        query = self.session.query(Invoice).filter(
            Invoice.partner_code == partner_code,
            Invoice.invoice_number == invoice_number,
            Invoice.registration_status == RegistrationStatus.REGISTERED)
        if exclude_id:
            query = query.filter(Invoice.id != exclude_id)
        return query.first()

    def find_earlier_sibling(self, invoice_id: int, partner_code: str,
                             invoice_number: str) -> Invoice | None:
        """Return an earlier-uploaded, successfully extracted invoice with
        the same duplicate key — the original a later copy duplicates."""
        return (self.session.query(Invoice)
                .filter(Invoice.id < invoice_id,
                        Invoice.partner_code == partner_code,
                        Invoice.invoice_number == invoice_number,
                        Invoice.extraction_status == ExtractionStatus.COMPLETED)
                .first())

    def stats_counts(self) -> dict:
        """Dashboard counters (total / processed / pending review /
        registered / failed) computed over all invoices."""
        invoices = self.list_all()
        return {
            "total": len(invoices),
            "processed": sum(1 for i in invoices
                             if i.extraction_status == ExtractionStatus.COMPLETED),
            "pending_review": sum(1 for i in invoices
                                  if i.review_status == ReviewStatus.PENDING),
            "registered": sum(1 for i in invoices
                              if i.registration_status == RegistrationStatus.REGISTERED),
            "registering": sum(1 for i in invoices
                               if i.registration_status == RegistrationStatus.REGISTERING),
            "failed": sum(1 for i in invoices
                          if i.extraction_status == ExtractionStatus.FAILED
                          or i.registration_status == RegistrationStatus.FAILED),
        }

    # -- writes --------------------------------------------------------
    def create(self, original_filename: str, stored_path: Path) -> Invoice:
        """Insert the upload record for a preserved original file.

        The multipart filename is attacker-controlled and is later joined
        onto directories (preview/extraction fallbacks), so only its base
        name is ever stored — path traversal is closed by construction.
        """
        safe_name = Path(original_filename).name or original_filename
        invoice = Invoice(original_filename=safe_name,
                          stored_filename=stored_path.name,
                          file_type=Path(safe_name).suffix.lower().lstrip("."))
        self.session.add(invoice)
        self.session.commit()
        self.session.refresh(invoice)
        return invoice

    def replace_lines(self, invoice: Invoice, lines: Iterable[LineData],
                      default_unit: bool = True) -> None:
        """Replace an invoice's line items (caller commits via save()).

        default_unit mirrors the extraction path, where a missing unit
        means a lump-sum line (式); the human-correction path passes False
        and stores exactly what the reviewer submitted.
        """
        (self.session.query(InvoiceLine)
         .filter(InvoiceLine.invoice_id == invoice.id).delete())
        for line in lines:
            self.session.add(InvoiceLine(
                invoice_id=invoice.id, description=line.description,
                quantity=line.quantity,
                unit=(line.unit or "式") if default_unit else line.unit,
                unit_price=line.unit_price, amount=line.amount,
                tax_code=line.tax_code))

    def add_log(self, invoice: Invoice, stage: str, status: str, message: str,
                meta: dict | None = None) -> None:
        """Append one audit-trail row and commit it immediately."""
        self.session.add(ProcessingLog(
            invoice_id=invoice.id, stage=stage, status=status, message=message,
            metadata_json=json.dumps(meta or {}, ensure_ascii=False)))
        self.session.commit()

    def delete_all(self) -> None:
        """Delete every log, line and invoice row (operator/batch reset)."""
        self.session.query(ProcessingLog).delete()
        self.session.query(InvoiceLine).delete()
        self.session.query(Invoice).delete()
        self.session.commit()

    def save(self) -> None:
        """Commit pending changes made through this repository."""
        self.session.commit()

    def refresh(self, invoice: Invoice) -> None:
        """Reload an invoice's persisted state."""
        self.session.refresh(invoice)
