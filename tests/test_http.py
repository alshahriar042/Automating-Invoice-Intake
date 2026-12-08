"""HTTP-layer tests (the review found NONE existed): page handlers, error
mapping, and template output encoding — exercised through TestClient with
the composition root overridden to an in-memory DB + a fake gateway."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import (get_accounting_gateway, get_db,
                          get_invoice_repository)
from app.db import Base
from app.main import app
from app.repositories.invoice_repository import InvoiceRepository

HOSTILE = "</script><script>alert(1)</script>"


class FakeGateway:
    """Full AccountingGateway double with configurable records."""

    def __init__(self, records=None):
        self._records = records or []

    def health(self):
        return {"status": "ok"}

    def get_partners(self):
        return [{"partner_code": "P-1001", "name": "Yamada", "aliases": [],
                 "registration_no": "T1010001000101"}]

    def get_tax_codes(self):
        return [{"tax_code": "T10", "rate": 0.10, "label": "Consumption tax 10%"}]

    def list_invoices(self):
        return list(self._records)

    def find_registration(self, pc, num):
        return None

    def register_invoice(self, payload):
        return {"accounting_id": "ACC-4242"}

    def clear_all(self):
        return {}


@pytest.fixture()
def env(tmp_path):
    # StaticPool + check_same_thread=False: TestClient serves requests
    # from a worker thread, and the session must be shareable with it.
    engine = create_engine("sqlite:///:memory:",
                           connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    repo = InvoiceRepository(session)
    gateway = FakeGateway()
    app.dependency_overrides[get_invoice_repository] = lambda: repo
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_accounting_gateway] = lambda: gateway
    yield repo, session, gateway
    app.dependency_overrides.clear()
    session.close()


@pytest.fixture()
def client():
    return TestClient(app, raise_server_exceptions=False)


def _invoice(repo, tmp_path, name="invoice_01.pdf", **kw):
    stored = tmp_path / "stored.pdf"
    stored.write_bytes(b"%PDF-fake")
    inv = repo.create(name, stored)
    for k, v in kw.items():
        setattr(inv, k, v)
    repo.save()
    return inv


def test_review_page_404_for_unknown_invoice(env, client):
    r = client.get("/invoices/9999/review")
    assert r.status_code == 404  # M5: used to be a 500


def test_review_page_renders_for_real_invoice(env, client, tmp_path):
    repo, _, _ = env
    inv = _invoice(repo, tmp_path)
    r = client.get(f"/invoices/{inv.id}/review")
    assert r.status_code == 200


def test_dashboard_and_list_pages_render(env, client, tmp_path):
    repo, _, _ = env
    _invoice(repo, tmp_path)
    assert client.get("/").status_code == 200
    assert client.get("/invoices").status_code == 200


def test_accounting_page_escapes_hostile_record_fields(env, client):
    _, _, gateway = env
    gateway._records = [{
        "accounting_id": "ACC-0001", "partner_code": "P-1001",
        "invoice_number": HOSTILE, "issue_date": "2026-01-07",
        "due_date": "2026-02-28", "subtotal": 100, "tax_amount": 10,
        "total_amount": 110, "line_count": 1}]
    r = client.get("/accounting")
    assert r.status_code == 200
    # H1 regression: the payload must not break out of the JSON script
    # block or the <pre>; tojson unicode-escapes the angle brackets.
    assert HOSTILE not in r.text
    assert "\\u003c/script\\u003e" in r.text


def test_approve_unvalidated_invoice_is_400(env, client, tmp_path):
    repo, _, _ = env
    inv = _invoice(repo, tmp_path)  # validation_status = PENDING
    r = client.post(f"/api/invoices/{inv.id}/approve")
    assert r.status_code == 400  # H2 at the HTTP layer
    assert "not been validated" in r.json()["detail"]


def test_update_registered_invoice_is_400(env, client, tmp_path):
    repo, _, _ = env
    inv = _invoice(repo, tmp_path, registration_status="REGISTERED",
                   accounting_id="ACC-0001", validation_status="PASSED")
    r = client.put(f"/api/invoices/{inv.id}", json={"supplier_name": "Changed"})
    assert r.status_code == 400


def test_register_happy_path_through_http(env, client, tmp_path):
    repo, _, _ = env
    inv = _invoice(repo, tmp_path, partner_code="P-1001",
                   invoice_number="YM-1", issue_date="2026-01-07",
                   due_date="2026-02-28", subtotal=1000, tax_amount=100,
                   total_amount=1100, validation_status="PASSED",
                   review_status="NOT_REQUIRED")
    from types import SimpleNamespace
    repo.replace_lines(inv, [SimpleNamespace(
        description="A", quantity=2, unit="pcs", unit_price=500,
        amount=1000, tax_code="T10")])
    repo.save()
    r = client.post(f"/api/invoices/{inv.id}/register")
    assert r.status_code == 200
    body = r.json()
    assert body["registration_status"] == "REGISTERED"
    assert body["accounting_id"] == "ACC-4242"


def test_upload_rejects_too_many_files(env, client):
    files = [("files", (f"f{i}.pdf", b"%PDF")) for i in range(21)]
    r = client.post("/api/invoices/upload", files=files)
    assert r.status_code == 400
    assert "Too many files" in r.json()["detail"]
