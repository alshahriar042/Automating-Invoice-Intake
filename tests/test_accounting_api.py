"""Accounting API integration tests against the REAL supplied mock API
(accounting_api.py run as a subprocess, unmodified)."""
import subprocess
import sys
import time
from pathlib import Path

import pytest

from app.core.exceptions import AccountingError
from app.integrations.accounting_client import AccountingClient

ROOT = Path(__file__).resolve().parent.parent
PAYLOAD = {
    "partner_code": "P-1001", "invoice_number": "TEST-001",
    "issue_date": "2026-01-07", "due_date": "2026-02-28", "currency": "JPY",
    "lines": [{"description": "Precision part A-100", "quantity": 120, "unit": "pcs",
               "unit_price": 1250, "amount": 150000, "tax_code": "T10"}],
    "subtotal": 150000, "tax_amount": 15000, "total_amount": 165000,
}


@pytest.fixture(scope="module")
def api():
    client = AccountingClient()
    if client.health():
        # An instance is already running that these tests did NOT start
        # (the supplied mock always binds :8080, so no dedicated port is
        # possible). The tests below clear_all() — running them would
        # wipe a developer's live demo registrations. Refuse instead.
        pytest.skip("An Accounting API instance is already running on "
                    ":8080 that these tests did not start; refusing to "
                    "run destructive tests against a live instance. Stop "
                    "it and re-run pytest.")
    proc = subprocess.Popen([sys.executable, str(ROOT / "accounting_api.py")],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        if client.health():
            break
        time.sleep(0.2)
    assert client.health(), "mock accounting API did not start"
    client.clear_all()
    yield client
    client.clear_all()
    proc.terminate()


def test_health_partners_tax_codes(api):
    partners = api.get_partners()
    assert {p["partner_code"] for p in partners} == {"P-1001", "P-1002", "P-1003", "P-1004", "P-1005"}
    assert {t["tax_code"] for t in api.get_tax_codes()} == {"T10", "T08"}


def test_successful_registration(api):
    data = api.register_invoice(PAYLOAD)
    assert data["accounting_id"].startswith("ACC-")
    assert api.find_registration("P-1001", "TEST-001") is not None


def test_duplicate_rejected_by_api(api):
    with pytest.raises(AccountingError) as e:
        api.register_invoice(PAYLOAD)
    assert e.value.code == "DUPLICATE_INVOICE"


def test_amount_mismatch_error(api):
    bad = dict(PAYLOAD, invoice_number="TEST-002", total_amount=999999)
    with pytest.raises(AccountingError) as e:
        api.register_invoice(bad)
    assert e.value.code == "AMOUNT_MISMATCH"


def test_unknown_partner_error(api):
    bad = dict(PAYLOAD, invoice_number="TEST-003", partner_code="P-9999")
    with pytest.raises(AccountingError) as e:
        api.register_invoice(bad)
    assert e.value.code == "PARTNER_NOT_FOUND"


def test_wrong_api_key_unauthorized():
    client = AccountingClient(api_key="wrong-key")
    with pytest.raises(AccountingError) as e:
        client.get_partners()
    assert e.value.code == "UNAUTHORIZED"
