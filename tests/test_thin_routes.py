"""Seams behind the thin invoice routes: upload intake orchestration,
presenter payload shaping, and original-file resolution."""
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.repositories.invoice_repository import InvoiceRepository
from app.services import (document_service, invoice_presenter, queue_service,
                          upload_service)


@pytest.fixture()
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


@pytest.fixture()
def repo(session):
    return InvoiceRepository(session)


def _make_invoice(repo, tmp_path, name="invoice_01.pdf"):
    stored = tmp_path / "stored.pdf"
    stored.write_bytes(b"%PDF-fake")
    return repo.create(name, stored)


def test_ingest_uploads_saves_creates_and_enqueues(session, repo, tmp_path, monkeypatch):
    monkeypatch.setattr(document_service.settings, "upload_dir", tmp_path / "up")
    enqueued = []
    monkeypatch.setattr(queue_service, "enqueue",
                        lambda invoice_id, force=False: enqueued.append(invoice_id) or 1)
    created, errors = upload_service.ingest_uploads(
        session, [("a.pdf", b"%PDF-1"), ("b.png", b"PNG")], repo)
    assert errors == []
    assert [i.original_filename for i in created] == ["a.pdf", "b.png"]
    assert all((tmp_path / "up" / i.stored_filename).exists() for i in created)
    assert enqueued == [i.id for i in created]
    assert any(log.stage == "upload" for log in created[0].logs)


def test_ingest_uploads_reports_rejected_files_per_file(session, repo, tmp_path, monkeypatch):
    # L8: one bad file must not make the whole batch look failed — the
    # good file is created + queued, the bad one is reported by name.
    monkeypatch.setattr(document_service.settings, "upload_dir", tmp_path / "up")
    enqueued = []
    monkeypatch.setattr(queue_service, "enqueue",
                        lambda invoice_id, force=False: enqueued.append(invoice_id) or 1)
    created, errors = upload_service.ingest_uploads(
        session, [("good.pdf", b"%PDF-1"), ("bad.exe", b"MZ")], repo)
    assert [i.original_filename for i in created] == ["good.pdf"]
    assert enqueued == [created[0].id]
    assert len(errors) == 1 and errors[0]["filename"] == "bad.exe"
    assert errors[0]["code"] == "UNSUPPORTED_FILE"


def test_presenter_detail_includes_lines_and_logs(repo, tmp_path):
    inv = _make_invoice(repo, tmp_path)
    repo.replace_lines(inv, [SimpleNamespace(
        description="Widget", quantity=2, unit="pcs",
        unit_price=500, amount=1000, tax_code="T10")])
    repo.add_log(inv, "upload", "COMPLETED", "saved")
    out = invoice_presenter.detail(inv)
    assert out["original_filename"] == "invoice_01.pdf"
    assert out["lines"][0]["description"] == "Widget"
    assert out["logs"][0]["stage"] == "upload"


def test_presenter_review_helpers(repo, tmp_path):
    inv = _make_invoice(repo, tmp_path)
    inv.validation_json = json.dumps({"passed": False, "blocking": ["X"]})
    assert invoice_presenter.parse_validation(inv)["blocking"] == ["X"]
    assert invoice_presenter.is_pdf(inv) is True
    inv.original_filename = "scan.png"
    inv.file_type = "png"
    assert invoice_presenter.is_pdf(inv) is False
    inv.validation_json = "{broken"
    assert invoice_presenter.parse_validation(inv) is None


def test_find_original_prefers_stored_then_falls_back(repo, tmp_path, monkeypatch):
    inv = _make_invoice(repo, tmp_path)
    monkeypatch.setattr(document_service.settings, "upload_dir", tmp_path)
    assert document_service.find_original(inv) == tmp_path / "stored.pdf"
    (tmp_path / "stored.pdf").unlink()
    assert document_service.find_original(inv) is not None  # samples folder copy
    inv.original_filename = "does_not_exist.pdf"
    assert document_service.find_original(inv) is None
