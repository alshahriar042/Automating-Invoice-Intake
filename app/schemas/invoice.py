from typing import Optional
from pydantic import BaseModel, ConfigDict


class LineIn(BaseModel):
    description: str
    quantity: Optional[int] = None
    unit: str = "式"
    unit_price: Optional[int] = None
    amount: int
    tax_code: str = "T10"


class InvoiceUpdate(BaseModel):
    supplier_name: Optional[str] = None
    partner_code: Optional[str] = None
    invoice_number: Optional[str] = None
    issue_date: Optional[str] = None
    due_date: Optional[str] = None
    lines: Optional[list[LineIn]] = None


class InvoiceOut(BaseModel):
    id: int
    original_filename: str
    supplier_name: Optional[str] = None
    partner_code: Optional[str] = None
    invoice_number: Optional[str] = None
    issue_date: Optional[str] = None
    due_date: Optional[str] = None
    currency: Optional[str] = "JPY"
    subtotal: Optional[int] = None
    tax_amount: Optional[int] = None
    total_amount: Optional[int] = None
    extraction_confidence: Optional[float] = None
    extraction_status: str
    validation_status: str
    review_status: str
    registration_status: str
    accounting_id: Optional[str] = None
    error_message: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)
