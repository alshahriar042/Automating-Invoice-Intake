"""Resilience fixes from the code review: M1 (failed extraction leaves a
terminal validation state), M2 (REGISTERING recovery), M3 (queue worker
logs failures instead of swallowing them)."""
import logging

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.exceptions import ExtractionError
from app.db import Base
from app.models.invoice import Invoice
from app.repositories.invoice_repository import InvoiceRepository
from app.services import invoice_service, queue_service

PARTNERS = [
    {"partner_code": "P-1001", "name": "株式会社山田製作所",
     "aliases": ["ヤマダ製作所"], "registration_no": "T1010001000101"},
]


class OwnRecordClient:
    """Gateway whose API already holds this invoice's record (as after a
    crash between the API POST and the local save)."""

    def health(self):
        return {"status": "ok"}

    def get_partners(self):
        return PARTNERS

    def get_tax_codes(self):
        return [{"tax_code": "T10", "rate": 0.10}]

    def list_invoices(self):
        return [{"accounting_id": "ACC-0007", "partner_code": "P-1001",
                 "invoice_number": "YM-1"}]

    def find_registration(self, pc, num):
        return {"accounting_id": "ACC-0007", "partner_code": pc,
                "invoice_number": num}

    def register_invoice(self, payload):
        raise AssertionError("must adopt, never re-POST")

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
                  supplier_name="株式会社山田製作所", partner_code="P-1001",
                  invoice_number="YM-1", issue_date="2026-01-07",
                  due_date="2026-02-28", currency="JPY",
                  subtotal=1000, tax_amount=100, total_amount=1100,
                  extraction_status="COMPLETED", extraction_confidence=0.99)
    fields.update(kw)
    inv = Invoice(**fields)
    db.add(inv)
    db.commit()
    db.refresh(inv)
    return inv


class _FailingExtractor:
    def extract(self, path, cache_key=None):
        raise ExtractionError("no provider could extract this")


def test_failed_extraction_leaves_terminal_validation_state(db, tmp_path):
    stored = tmp_path / "x.pdf"
    stored.write_bytes(b"x")
    inv = InvoiceRepository(db).create("x.pdf", stored)
    invoice_service.process(db, inv, extractor=_FailingExtractor())
    assert inv.extraction_status == "FAILED"
    # M1: was PENDING forever, which kept the list page auto-reloading.
    assert inv.validation_status == "FAILED"


def test_registering_invoice_adopts_its_own_record_on_retry(db):
    inv = _invoice(db, validation_status="PASSED", review_status="NOT_REQUIRED",
                   registration_status="REGISTERING")
    out = invoice_service.register(db, inv, OwnRecordClient())
    # M2: the crashed attempt's own record is adopted — not misclassified
    # as another upload's duplicate (which used to FAIL the invoice).
    assert out.registration_status == "REGISTERED"
    assert out.accounting_id == "ACC-0007"
    assert out.validation_status == "PASSED"


def test_recover_stale_registrations_resets_and_audits(db):
    stuck = _invoice(db, registration_status="REGISTERING")
    fine = _invoice(db, invoice_number="YM-2")
    reset = invoice_service.recover_stale_registrations(db)
    assert reset == 1
    db.refresh(stuck)
    assert stuck.registration_status == "NOT_REGISTERED"
    assert any(log.stage == "registration" and log.status == "RECOVERED"
               for log in stuck.logs)
    assert fine.registration_status == "NOT_REGISTERED"  # untouched default


def test_registering_is_surfaced_in_stats(db):
    _invoice(db, registration_status="REGISTERING")
    counts = InvoiceRepository(db).stats_counts()
    assert counts["registering"] == 1


def test_queue_worker_logs_failures_instead_of_swallowing(db, monkeypatch, caplog):
    inv = _invoice(db, extraction_status="PENDING")
    factory = sessionmaker(bind=db.get_bind())
    monkeypatch.setattr(queue_service, "SessionLocal", factory)

    def boom(session, invoice):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(invoice_service, "process", boom)
    with caplog.at_level(logging.ERROR, logger="app.services.queue_service"):
        queue_service._process_one(inv.id, force=False)  # must not raise
    assert any("Queue worker failed" in r.message and r.exc_info
               for r in caplog.records)
