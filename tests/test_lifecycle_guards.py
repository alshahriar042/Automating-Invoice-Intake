"""Lifecycle-state guards (review finding H2) + structured partner
issue tracking (L5).

Regression for the reproduced bug: approving a never-validated invoice
used to succeed and overwrite its totals with recomputed zeros.
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.exceptions import AppError
from app.db import Base
from app.models.invoice import Invoice
from app.models.invoice_line import InvoiceLine
from app.schemas.invoice import InvoiceUpdate, LineIn
from app.services import invoice_service
from app.services.validation_service import validate

PARTNERS = [
    {"partner_code": "P-1001", "name": "株式会社山田製作所",
     "aliases": ["ヤマダ製作所", "山田製作所"], "registration_no": "T1010001000101"},
]


class FakeClient:
    def health(self):
        return {"status": "ok"}

    def get_partners(self):
        return PARTNERS

    def get_tax_codes(self):
        return [{"tax_code": "T10", "rate": 0.10}, {"tax_code": "T08", "rate": 0.08}]

    def list_invoices(self):
        return []

    def find_registration(self, pc, num):
        return None

    def register_invoice(self, payload):
        return {"accounting_id": "ACC-0099"}

    def clear_all(self):
        return {}


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _invoice(db, **kw):
    fields = dict(original_filename="a.pdf", stored_filename="a.pdf",
                  supplier_name="株式会社山田製作所", invoice_number="YM-1",
                  issue_date="2026-01-07", due_date="2026-02-28", currency="JPY",
                  subtotal=1000, tax_amount=100, total_amount=1100,
                  extraction_status="COMPLETED", extraction_confidence=0.99,
                  raw_extraction_json='{"registration_no": "T1010001000101", '
                                      '"handwriting_notes": []}')
    fields.update(kw)
    inv = Invoice(**fields)
    db.add(inv)
    db.commit()
    db.refresh(inv)
    db.add(InvoiceLine(invoice_id=inv.id, description="A", quantity=2, unit="pcs",
                       unit_price=500, amount=1000, tax_code="T10"))
    db.commit()
    return inv


def test_approve_before_validation_is_refused_and_totals_survive(db):
    inv = _invoice(db)  # validation_status defaults to PENDING
    assert inv.validation_status == "PENDING"
    with pytest.raises(AppError) as e:
        invoice_service.approve(db, inv)
    assert e.value.code == "VALIDATION_REQUIRED"
    db.refresh(inv)
    # The reproduced bug overwrote these with 0/0/0.
    assert (inv.subtotal, inv.tax_amount, inv.total_amount) == (1000, 100, 1100)
    assert inv.review_status != "APPROVED"


def test_approve_failed_validation_still_refused(db):
    inv = _invoice(db, validation_status="FAILED")
    with pytest.raises(AppError) as e:
        invoice_service.approve(db, inv)
    assert e.value.code == "VALIDATION_BLOCKED"


def test_registered_invoice_cannot_be_mutated(db):
    inv = _invoice(db, validation_status="PASSED", review_status="NOT_REQUIRED",
                   registration_status="REGISTERED", accounting_id="ACC-0001")
    with pytest.raises(AppError) as e:
        invoice_service.update_invoice(db, inv, InvoiceUpdate(supplier_name="Changed"))
    assert e.value.code == "ALREADY_REGISTERED"
    with pytest.raises(AppError):
        invoice_service.approve(db, inv)
    with pytest.raises(AppError):
        invoice_service.run_validation(db, inv, FakeClient())
    db.refresh(inv)
    assert inv.supplier_name == "株式会社山田製作所"
    assert inv.validation_status == "PASSED"  # not flipped back by re-validation


def test_needs_review_invoice_can_still_be_corrected_and_approved(db):
    inv = _invoice(db, total_amount=1101)  # printed total ¥1 out
    invoice_service.run_validation(db, inv, FakeClient())
    assert inv.validation_status == "NEEDS_REVIEW"
    invoice_service.update_invoice(db, inv, InvoiceUpdate(
        lines=[LineIn(description="A", quantity=2, unit="pcs", unit_price=500,
                      amount=1000, tax_code="T10")]))
    invoice_service.approve(db, inv)
    assert inv.review_status == "APPROVED" and inv.total_amount == 1100


def test_partner_blocks_are_tracked_structurally():
    data = {"supplier_name": "知らない商店", "registration_no": "T0000000000000",
            "invoice_number": "X-1", "issue_date": "2026-01-07",
            "due_date": "2026-02-28",
            "lines": [{"description": "x", "quantity": None, "unit": "式",
                       "unit_price": None, "amount": 100, "tax_code": "T10"}],
            "subtotal": 100, "tax_amount": 10, "total_amount": 110}
    r = validate(data, PARTNERS)
    assert r.status == "FAILED"
    assert r.partner_blocking and all(b in r.blocking for b in r.partner_blocking)
    # Lifting exactly the partner blocks leaves no partner text-matching:
    remaining = [b for b in r.blocking if b not in r.partner_blocking]
    assert remaining == []
