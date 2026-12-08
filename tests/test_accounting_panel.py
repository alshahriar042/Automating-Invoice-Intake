"""Accounting panel service: overview aggregation + demo reset logic
(lives in the service layer; the routes only map HTTP)."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.statuses import RegistrationStatus
from app.db import Base
from app.repositories.invoice_repository import InvoiceRepository
from app.services import accounting_panel_service


class FakeGateway:
    """In-memory AccountingGateway double."""

    def __init__(self, records=None, healthy=True):
        self._records = records or []
        self._healthy = healthy
        self.cleared = False

    def health(self):
        return {"status": "ok"} if self._healthy else {}

    def list_invoices(self):
        return list(self._records)

    def get_partners(self):
        return [{"partner_code": "P-1001", "name": "Yamada"}]

    def get_tax_codes(self):
        # The API's real shape: {"tax_code", "rate", "label"}.
        return [{"tax_code": "T10", "rate": 0.10, "label": "Consumption tax 10%"}]

    def find_registration(self, partner_code, invoice_number):
        return None

    def register_invoice(self, payload):
        return {"accounting_id": "ACC-9999"}

    def clear_all(self):
        self.cleared = True
        self._records = []
        return 0


@pytest.fixture()
def repo(tmp_path):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield InvoiceRepository(session)
    session.close()


def _record(subtotal, tax, total):
    return {"accounting_id": "ACC-0001", "subtotal": subtotal,
            "tax_amount": tax, "total_amount": total}


def test_overview_aggregates_totals_from_the_api():
    gw = FakeGateway(records=[_record(100, 10, 110), _record(200, 16, 216)])
    data = accounting_panel_service.overview(gw)
    assert data["api_ok"] is True
    assert data["totals"] == {"count": 2, "subtotal": 300,
                              "tax_amount": 26, "total_amount": 326}
    assert data["partners"][0]["partner_code"] == "P-1001"
    assert data["tax_codes"][0]["tax_code"] == "T10"
    assert data["tax_codes"][0]["rate"] == 0.10


def test_overview_when_api_is_down_returns_empty_payload():
    data = accounting_panel_service.overview(FakeGateway(healthy=False))
    assert data["api_ok"] is False
    assert data["records"] == [] and data["totals"]["count"] == 0


def test_clear_registrations_resets_local_invoices(repo, tmp_path):
    stored = tmp_path / "a.pdf"
    stored.write_bytes(b"x")
    inv = repo.create("a.pdf", stored)
    inv.registration_status = RegistrationStatus.REGISTERED
    inv.accounting_id = "ACC-0001"
    repo.save()
    other = repo.create("b.pdf", stored)

    gw = FakeGateway(records=[_record(1, 0, 1)])
    reset = accounting_panel_service.clear_registrations(repo, gw)

    assert gw.cleared is True and reset == 1
    assert inv.registration_status == RegistrationStatus.NOT_REGISTERED
    assert inv.accounting_id is None
    assert other.registration_status == RegistrationStatus.NOT_REGISTERED
    assert any(log.stage == "registration" and log.status == "CLEARED"
               for log in inv.logs)
