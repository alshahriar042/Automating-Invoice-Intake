from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime, timezone

from app.db import Base


class ProcessingLog(Base):
    """Audit trail: every extraction, correction, validation and registration
    event for an invoice is recorded here."""
    __tablename__ = "processing_logs"

    id = Column(Integer, primary_key=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id"), nullable=False, index=True)
    stage = Column(String(32), nullable=False)    # upload/extraction/validation/review/registration
    status = Column(String(32), nullable=False)
    message = Column(Text)
    metadata_json = Column(Text)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    invoice = relationship("Invoice", back_populates="logs")
