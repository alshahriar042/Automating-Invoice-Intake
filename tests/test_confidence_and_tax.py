"""M4 (missing confidence must not read as perfect) and M7 (tax rates
driven by the API's GET /tax-codes, not a hardcoded table)."""
from types import SimpleNamespace

from app.schemas.extraction import ExtractionResult
from app.services import accounting_service
from app.services.validation_service import (compute_totals, rates_from_api,
                                             validate)

PARTNERS = [
    {"partner_code": "P-1001", "name": "株式会社山田製作所",
     "aliases": ["ヤマダ製作所"], "registration_no": "T1010001000101"},
]


def test_missing_confidence_defaults_to_zero_not_one():
    assert ExtractionResult().critical_confidence() == 0.0
    assert ExtractionResult(confidence={}).critical_confidence() == 0.0


def test_present_confidence_still_used():
    assert ExtractionResult(overall_confidence=0.9).critical_confidence() == 0.9
    r = ExtractionResult(confidence={"invoice_number": 0.7, "total_amount": 0.99})
    assert r.critical_confidence() == 0.7


def test_missing_confidence_routes_to_mandatory_review():
    # End-to-end through validate(): no confidence evidence -> below the
    # review floor -> NEEDS_REVIEW, never auto-eligible.
    data = {"supplier_name": "株式会社山田製作所", "registration_no": "T1010001000101",
            "invoice_number": "X-1", "issue_date": "2026-01-07",
            "due_date": "2026-02-28", "critical_confidence": 0.0,
            "lines": [{"description": "A", "quantity": 2, "unit": "pcs",
                       "unit_price": 500, "amount": 1000, "tax_code": "T10"}],
            "subtotal": 1000, "tax_amount": 100, "total_amount": 1100}
    r = validate(data, PARTNERS)
    assert r.status == "NEEDS_REVIEW"
    assert any("mandatory human review" in i for i in r.review_issues)


def test_rates_from_api_builds_table_and_falls_back():
    rows = [{"tax_code": "T10", "rate": 0.10}, {"tax_code": "T05", "rate": 0.05},
            {"tax_code": "BAD", "rate": None}]
    assert rates_from_api(rows) == {"T10": 0.10, "T05": 0.05}
    assert rates_from_api([]) == {"T10": 0.10, "T08": 0.08}  # offline fallback


def test_new_api_tax_code_recomputes_instead_of_skipping():
    # M7 repro: a T05 line used to pass the unknown-code check but skip
    # recomputation entirely (and register with ¥0 tax for that code).
    data = {"supplier_name": "株式会社山田製作所", "registration_no": "T1010001000101",
            "invoice_number": "X-5", "issue_date": "2026-01-07",
            "due_date": "2026-02-28", "critical_confidence": 0.99,
            "lines": [{"description": "A", "quantity": 1, "unit": "式",
                       "unit_price": None, "amount": 2000, "tax_code": "T05"}],
            "subtotal": 2000, "tax_amount": 100, "total_amount": 2100}
    r = validate(data, PARTNERS, tax_codes={"T05"}, tax_rates={"T05": 0.05})
    assert r.status == "PASSED"
    assert r.computed["tax_by_code"] == {"T05": 100}
    assert compute_totals(data["lines"], {"T05": 0.05})["total_amount"] == 2100


def test_build_payload_taxes_new_code_from_rates():
    inv = SimpleNamespace(
        partner_code="P-1001", invoice_number="X-5", issue_date="2026-01-07",
        due_date="2026-02-28",
        lines=[SimpleNamespace(description="A", quantity=1, unit="式",
                               unit_price=None, amount=2000, tax_code="T05")])
    payload = accounting_service.build_payload(inv, rates={"T05": 0.05})
    assert payload["tax_amount"] == 100 and payload["total_amount"] == 2100
