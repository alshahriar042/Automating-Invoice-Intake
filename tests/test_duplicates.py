"""Duplicate detection + supplier matching + human correction/revalidation."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models.invoice import Invoice
from app.models.invoice_line import InvoiceLine
from app.schemas.invoice import InvoiceUpdate, LineIn
from app.services import invoice_service
from app.services.duplicate_service import is_duplicate_local
from app.services.supplier_service import match_partner
from app.services.validation_service import validate

PARTNERS = [
    {"partner_code": "P-1001", "name": "株式会社山田製作所",
     "aliases": ["ヤマダ製作所", "山田製作所"], "registration_no": "T1010001000101"},
    {"partner_code": "P-1002", "name": "有限会社佐藤商店",
     "aliases": ["佐藤商店"], "registration_no": "T2020002000202"},
]


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


class FakeClient:
    """Full AccountingGateway double (all seven protocol methods)."""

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
        return {"accounting_id": "ACC-0001"}

    def clear_all(self):
        return {}


def test_match_by_registration_number_beats_short_name():
    m = match_partner("ヤマダ製作所", "T1010001000101", PARTNERS)
    assert m["partner_code"] == "P-1001" and m["matched_by"] == "registration_no"


def test_match_exact_name_and_alias():
    assert match_partner("株式会社山田製作所", None, PARTNERS)["matched_by"] == "exact_name"
    assert match_partner("佐藤商店", None, PARTNERS)["partner_code"] == "P-1002"


def test_normalized_match_is_suggestion_only():
    m = match_partner("山田製作所", None, PARTNERS)  # alias covers this; use a variant:
    m2 = match_partner("山田製作所（本社）", None, PARTNERS)
    assert m2["partner_code"] is None  # never auto-selected


def test_unknown_supplier_blocked():
    r = validate({"supplier_name": "新星ロジスティクス株式会社", "registration_no": "T9090009000909",
                  "invoice_number": "SSL-1", "issue_date": "2026-02-03", "due_date": "2026-03-31",
                  "lines": [{"description": "x", "quantity": None, "unit": "式",
                             "unit_price": None, "amount": 100, "tax_code": "T10"}],
                  "subtotal": 100, "tax_amount": 10, "total_amount": 110}, PARTNERS)
    assert r.status == "FAILED" and any("PARTNER_NOT_FOUND" in b for b in r.blocking)


def test_duplicate_flag_blocks_validation():
    data = {"supplier_name": "株式会社山田製作所", "registration_no": "T1010001000101",
            "invoice_number": "YM-2026-0107", "issue_date": "2026-01-07", "due_date": "2026-02-28",
            "lines": [{"description": "x", "quantity": None, "unit": "式", "unit_price": None,
                       "amount": 100, "tax_code": "T10"}],
            "subtotal": 100, "tax_amount": 10, "total_amount": 110}
    r = validate(data, PARTNERS, duplicate=True)
    assert r.status == "FAILED" and any("Duplicate" in b for b in r.blocking)


def test_duplicate_local_db(db):
    inv = Invoice(original_filename="a.pdf", stored_filename="a.pdf", partner_code="P-1001",
                  invoice_number="YM-2026-0107", registration_status="REGISTERED")
    db.add(inv); db.commit()
    assert is_duplicate_local(db, "P-1001", "YM-2026-0107") is True
    assert is_duplicate_local(db, "P-1001", "YM-2026-0107", exclude_id=inv.id) is False
    assert is_duplicate_local(db, "P-1001", "OTHER") is False


def _completed_invoice(db, filename):
    inv = Invoice(original_filename=filename, stored_filename=filename,
                  supplier_name="株式会社山田製作所", invoice_number="YM-2026-0107",
                  issue_date="2026-01-07", due_date="2026-02-28", currency="JPY",
                  subtotal=1000, tax_amount=100, total_amount=1100,
                  extraction_status="COMPLETED", extraction_confidence=0.99,
                  raw_extraction_json='{"registration_no": "T1010001000101", "handwriting_notes": []}')
    db.add(inv); db.commit(); db.refresh(inv)
    db.add(InvoiceLine(invoice_id=inv.id, description="A", quantity=2, unit="pcs",
                       unit_price=500, amount=1000, tax_code="T10"))
    db.commit()
    return inv


def test_batch_duplicate_flags_only_the_later_upload(db):
    first = _completed_invoice(db, "invoice_01.pdf")
    second = _completed_invoice(db, "invoice_07.jpg")
    invoice_service.run_validation(db, first, FakeClient())
    assert first.validation_status == "PASSED"  # the original is never flagged
    invoice_service.run_validation(db, second, FakeClient())
    assert second.validation_status == "FAILED"
    assert "Duplicate" in (second.validation_json or "")


def test_register_never_adopts_another_uploads_record(db):
    from app.core.exceptions import AppError

    class AlreadyThereClient(FakeClient):
        def find_registration(self, pc, num):
            return {"accounting_id": "ACC-0001", "partner_code": pc,
                    "invoice_number": num}

    inv = _completed_invoice(db, "invoice_07.jpg")
    inv.validation_status = "PASSED"
    inv.review_status = "NOT_REQUIRED"
    db.commit()
    with pytest.raises(AppError):
        invoice_service.register(db, inv, AlreadyThereClient())
    assert inv.registration_status != "REGISTERED"
    assert inv.accounting_id is None
    assert inv.validation_status == "FAILED"


def test_human_correction_and_revalidation(db):
    inv = Invoice(original_filename="x.pdf", stored_filename="x.pdf",
                  supplier_name="株式会社山田製作所", invoice_number="X-9",
                  issue_date="2026-01-07", due_date="2026-02-28", currency="JPY",
                  subtotal=1000, tax_amount=100, total_amount=1101,  # printed total wrong
                  extraction_confidence=0.99)
    db.add(inv); db.commit(); db.refresh(inv)
    db.add(InvoiceLine(invoice_id=inv.id, description="A", quantity=2, unit="pcs",
                       unit_price=500, amount=1000, tax_code="T10"))
    db.commit()
    inv.raw_extraction_json = '{"registration_no": "T1010001000101", "handwriting_notes": []}'
    db.commit()
    invoice_service.run_validation(db, inv, FakeClient())
    assert inv.validation_status == "NEEDS_REVIEW"
    # Reviewer corrects via the same update path the UI uses, then approves:
    invoice_service.update_invoice(db, inv, InvoiceUpdate(
        lines=[LineIn(description="A", quantity=2, unit="pcs", unit_price=500,
                      amount=1000, tax_code="T10")]))
    invoice_service.approve(db, inv)  # accepts recomputed totals
    assert inv.review_status == "APPROVED" and inv.total_amount == 1100
    from app.models.processing_log import ProcessingLog
    stages = [(l.stage, l.status) for l in
              db.query(ProcessingLog).filter(ProcessingLog.invoice_id == inv.id).all()]
    assert ("review", "CORRECTED") in stages and ("review", "APPROVED") in stages
