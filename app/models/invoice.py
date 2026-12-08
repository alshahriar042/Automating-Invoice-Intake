from sqlalchemy import Column, Integer, String, Float, Text, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime, timezone

from app.core.statuses import (ExtractionStatus, RegistrationStatus,
                               ReviewStatus, ValidationStatus)
from app.db import Base


def _now():
    return datetime.now(timezone.utc)


class Invoice(Base):
    __tablename__ = "invoices"

    id = Column(Integer, primary_key=True)
    original_filename = Column(String(255), nullable=False)
    stored_filename = Column(String(255), nullable=False)
    file_type = Column(String(16))
    supplier_name = Column(String(255))
    partner_code = Column(String(32), index=True)
    invoice_number = Column(String(64), index=True)
    issue_date = Column(String(10))
    due_date = Column(String(10))
    currency = Column(String(8), default="JPY")
    subtotal = Column(Integer)
    tax_amount = Column(Integer)
    total_amount = Column(Integer)
    extraction_confidence = Column(Float)
    extraction_status = Column(String(24), default=ExtractionStatus.PENDING.value)
    validation_status = Column(String(24), default=ValidationStatus.PENDING.value)
    review_status = Column(String(24), default=ReviewStatus.PENDING.value)
    registration_status = Column(String(24), default=RegistrationStatus.NOT_REGISTERED.value)
    accounting_id = Column(String(32))
    raw_extraction_json = Column(Text)
    corrected_data_json = Column(Text)
    validation_json = Column(Text)
    error_message = Column(Text)
    created_at = Column(DateTime, default=_now)
    updated_at = Column(DateTime, default=_now, onupdate=_now)

    lines = relationship("InvoiceLine", back_populates="invoice", cascade="all, delete-orphan")
    logs = relationship("ProcessingLog", back_populates="invoice", cascade="all, delete-orphan")
