from typing import Optional
from pydantic import BaseModel


class ExtractedLine(BaseModel):
    description: str
    quantity: Optional[int] = None
    unit: str = "式"
    unit_price: Optional[int] = None
    amount: int
    tax_code: str = "T10"
    tax_rate: Optional[int] = None
    confidence: Optional[float] = None
    # Note: the tax_rate -> tax_code conversion lives in
    # ai_extraction_service.normalise_extraction, not in a validator here.


class ExtractionResult(BaseModel):
    """Strict schema for AI extraction output.
    Malformed LLM output fails here and is never silently accepted."""
    supplier_name: Optional[str] = None
    invoice_number: Optional[str] = None
    issue_date: Optional[str] = None
    due_date: Optional[str] = None
    registration_no: Optional[str] = None
    currency: str = "JPY"
    lines: list[ExtractedLine] = []
    subtotal: Optional[int] = None
    tax_amount: Optional[int] = None
    total_amount: Optional[int] = None
    confidence: dict = {}
    overall_confidence: Optional[float] = None
    warnings: list[str] = []
    missing_fields: list[str] = []
    handwriting_notes: list[str] = []
    method: str = "unknown"

    def critical_confidence(self) -> float:
        vals = [v for k, v in (self.confidence or {}).items()
                if k in ("supplier_name", "invoice_number", "issue_date", "due_date", "total_amount")]
        if self.overall_confidence is not None:
            vals.append(self.overall_confidence)
        # No confidence evidence at all means UNKNOWN, not perfect: 0.0
        # routes the invoice to mandatory human review. Defaulting to 1.0
        # inverted the safety rule (uncertainty must route to humans).
        return min(vals) if vals else 0.0
