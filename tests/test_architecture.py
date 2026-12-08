"""Tests for the Clean Code / SOLID seams: the invoice repository, the
extraction provider chain, and the core protocols (Dependency Inversion /
Open-Closed). These cover structure, not business rules — those live in
test_validation / test_duplicates / test_accounting_api / test_extraction.
"""
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.exceptions import ExtractionError
from app.core.interfaces import AccountingGateway, ExtractionProvider
from app.db import Base
from app.integrations.accounting_client import AccountingClient
from app.models.invoice import Invoice
from app.repositories.invoice_repository import InvoiceRepository
from app.schemas.extraction import ExtractionResult
from app.services.ai_extraction_service import (CacheExtractionProvider,
                                                ExtractionChain,
                                                default_chain)

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def repo():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield InvoiceRepository(session)
    session.close()


def _line(amount=1000):
    return SimpleNamespace(description="A", quantity=2, unit="pcs",
                           unit_price=500, amount=amount, tax_code="T10")


def test_repository_create_get_list_and_page(repo, tmp_path):
    stored = tmp_path / "stored.pdf"
    stored.write_bytes(b"x")
    inv = repo.create("invoice_01.pdf", stored)
    assert inv.id is not None and inv.stored_filename == "stored.pdf"
    assert inv.extraction_status == "PENDING"  # model default, unchanged
    assert repo.get(inv.id).original_filename == "invoice_01.pdf"
    assert repo.get(9999) is None
    total, page = repo.list_page(skip=0, limit=10)
    assert total == 1 and page[0].id == inv.id
    total, page = repo.list_page(registration_status="REGISTERED")
    assert total == 0 and page == []


def test_repository_lines_logs_and_stats(repo, tmp_path):
    stored = tmp_path / "s.pdf"
    stored.write_bytes(b"x")
    inv = repo.create("a.pdf", stored)
    repo.replace_lines(inv, [_line(1000), _line(500)])
    repo.save()
    repo.refresh(inv)
    assert [l.amount for l in inv.lines] == [1000, 500]
    repo.add_log(inv, "upload", "COMPLETED", "stored")
    assert inv.logs[0].stage == "upload"
    counts = repo.stats_counts()
    assert counts == {"total": 1, "processed": 0, "pending_review": 1,
                      "registered": 0, "registering": 0, "failed": 0}


def test_repository_duplicate_queries(repo, tmp_path):
    stored = tmp_path / "s.pdf"
    stored.write_bytes(b"x")
    first = repo.create("invoice_01.pdf", stored)
    first.partner_code, first.invoice_number = "P-1001", "YM-2026-0107"
    first.extraction_status = "COMPLETED"
    first.registration_status = "REGISTERED"
    repo.save()
    second = repo.create("invoice_07.jpg", stored)
    second.partner_code, second.invoice_number = "P-1001", "YM-2026-0107"
    repo.save()
    assert repo.find_registered_match("P-1001", "YM-2026-0107").id == first.id
    assert repo.find_registered_match("P-1001", "YM-2026-0107",
                                      exclude_id=first.id) is None
    assert repo.find_earlier_sibling(second.id, "P-1001", "YM-2026-0107").id == first.id
    assert repo.find_earlier_sibling(first.id, "P-1001", "YM-2026-0107") is None
    assert [i.id for i in repo.list_registered()] == [first.id]


class _DecliningProvider:
    def try_extract(self, path, cache_key=None):
        return None


class _FixedProvider:
    def __init__(self):
        self.seen = []

    def try_extract(self, path, cache_key=None):
        self.seen.append((path, cache_key))
        return ExtractionResult(supplier_name="fixed", method="stub")


def test_provider_chain_falls_back_in_order(tmp_path):
    fixed = _FixedProvider()
    chain = ExtractionChain([_DecliningProvider(), fixed])
    result = chain.extract(tmp_path / "x.pdf", cache_key="x")
    assert result.supplier_name == "fixed" and result.method == "stub"
    assert fixed.seen[0][1] == "x"


def test_provider_chain_raises_when_all_decline(tmp_path):
    chain = ExtractionChain([_DecliningProvider()])
    with pytest.raises(ExtractionError):
        chain.extract(tmp_path / "x.pdf")


def test_cache_provider_hit_and_miss(tmp_path):
    cache = CacheExtractionProvider()
    hit = cache.try_extract(ROOT / "invoices" / "invoice_01.pdf")
    assert hit is not None and hit.invoice_number == "YM-2026-0107"
    assert cache.try_extract(tmp_path / "nope.pdf", cache_key="nope") is None


def test_protocols_are_satisfied_by_adapters():
    assert isinstance(AccountingClient(), AccountingGateway)
    assert isinstance(default_chain(), ExtractionProvider)


def test_gateway_adapter_matches_protocol_signatures():
    # runtime_checkable isinstance only checks method NAMES; also pin the
    # parameter names so signature drift in the adapter is caught.
    import inspect
    for name in ("health", "get_partners", "get_tax_codes", "list_invoices",
                 "find_registration", "register_invoice", "clear_all"):
        proto_params = list(inspect.signature(
            getattr(AccountingGateway, name)).parameters)
        impl_params = list(inspect.signature(
            getattr(AccountingClient, name)).parameters)
        assert proto_params == impl_params, name
