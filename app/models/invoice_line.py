from sqlalchemy import Column, Integer, String, ForeignKey
from sqlalchemy.orm import relationship

from app.db import Base


class InvoiceLine(Base):
    __tablename__ = "invoice_lines"

    id = Column(Integer, primary_key=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id"), nullable=False, index=True)
    description = Column(String(512), nullable=False)
    quantity = Column(Integer, nullable=True)
    unit = Column(String(64), nullable=False, default="式")
    unit_price = Column(Integer, nullable=True)
    amount = Column(Integer, nullable=False)
    tax_code = Column(String(8), nullable=False)

    invoice = relationship("Invoice", back_populates="lines")
