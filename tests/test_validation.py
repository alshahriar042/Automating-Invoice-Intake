"""Validation engine tests: dates, subtotal, tax T10/T08/mixed, floor rounding,
confidence routing."""
from app.services.validation_service import compute_totals, validate

PARTNERS = [
    {"partner_code": "P-1001", "name": "株式会社山田製作所",
     "aliases": ["ヤマダ製作所", "山田製作所"], "registration_no": "T1010001000101"},
    {"partner_code": "P-1003", "name": "東京フーズ株式会社",
     "aliases": ["東京フーズ"], "registration_no": "T3030003000303"},
]


def base(**over):
    d = {"supplier_name": "株式会社山田製作所", "registration_no": "T1010001000101",
         "invoice_number": "X-1", "issue_date": "2026-01-07", "due_date": "2026-02-28",
         "currency": "JPY", "critical_confidence": 0.99,
         "lines": [{"description": "A", "quantity": 2, "unit": "pcs", "unit_price": 500,
                    "amount": 1000, "tax_code": "T10"}],
         "subtotal": 1000, "tax_amount": 100, "total_amount": 1100}
    d.update(over)
    return d


def test_subtotal_is_sum_of_lines():
    t = compute_totals([{"amount": 100, "tax_code": "T10"}, {"amount": 250, "tax_code": "T10"}])
    assert t["subtotal"] == 350


def test_tax_t10():
    t = compute_totals([{"amount": 1000, "tax_code": "T10"}])
    assert t["tax_amount"] == 100 and t["total_amount"] == 1100


def test_tax_t08():
    t = compute_totals([{"amount": 1000, "tax_code": "T08"}])
    assert t["tax_amount"] == 80 and t["total_amount"] == 1080


def test_mixed_tax_invoice_03_shape():
    # invoice_03: 8% lines 75,840 -> floor 6,067; 10% lines 39,500 -> 3,950; total tax 10,017
    lines = [{"amount": 75840, "tax_code": "T08"}, {"amount": 39500, "tax_code": "T10"}]
    t = compute_totals(lines)
    assert t["tax_by_code"] == {"T08": 6067, "T10": 3950}
    assert t["tax_amount"] == 10017 and t["total_amount"] == 125357


def test_floor_rounding():
    assert compute_totals([{"amount": 999, "tax_code": "T08"}])["tax_amount"] == 79   # 79.92 -> 79
    assert compute_totals([{"amount": 1055, "tax_code": "T10"}])["tax_amount"] == 105  # 105.5 -> 105


def test_clean_invoice_passes():
    r = validate(base(), PARTNERS)
    assert r.status == "PASSED" and r.partner_code == "P-1001"


def test_due_before_issue_is_blocking():
    r = validate(base(due_date="2026-01-01"), PARTNERS)
    assert r.status == "FAILED" and any("Due date" in b for b in r.blocking)


def test_invalid_calendar_date_is_blocking():
    r = validate(base(issue_date="2026-02-30"), PARTNERS)
    assert r.status == "FAILED"


def test_missing_fields_blocking():
    r = validate(base(invoice_number=None, lines=[]), PARTNERS)
    assert r.status == "FAILED" and len(r.blocking) >= 2


def test_printed_total_mismatch_needs_review_not_pass():
    # invoice_09 shape: printed total 1 yen above recomputed
    r = validate(base(total_amount=1101), PARTNERS)
    assert r.status == "NEEDS_REVIEW"
    assert r.computed["total_amount"] == 1100


def test_unknown_tax_code_blocking():
    r = validate(base(lines=[{"description": "A", "quantity": None, "unit": "lot",
                              "unit_price": None, "amount": 100, "tax_code": "T05"}]), PARTNERS)
    assert r.status == "FAILED"


def test_low_confidence_mandatory_review_but_high_confidence_cannot_override_mismatch():
    r = validate(base(critical_confidence=0.5), PARTNERS)
    assert r.status == "NEEDS_REVIEW"
    r2 = validate(base(total_amount=9999), PARTNERS)  # confidence 0.99, amounts wrong
    assert r2.status == "NEEDS_REVIEW"  # mismatch wins over confidence


def test_negative_discount_line():
    lines = [{"description": "items", "quantity": None, "unit": "式", "unit_price": None,
              "amount": 570000, "tax_code": "T10"},
             {"description": "値引き", "quantity": None, "unit": "式", "unit_price": None,
              "amount": -30000, "tax_code": "T10"}]
    r = validate(base(lines=lines, subtotal=540000, tax_amount=54000, total_amount=594000), PARTNERS)
    assert r.status == "PASSED"
