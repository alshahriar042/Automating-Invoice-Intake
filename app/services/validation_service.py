"""Deterministic validation engine. Never calls an LLM.

Tax is recomputed exactly as the accounting API does: per tax code, on that
code's subtotal, rounded DOWN (floor). Confidence is only a routing signal —
it never overrides an amount or supplier mismatch.

Issue severities:
- blocking: registration is impossible/unsafe (missing fields, unknown
  partner, unknown tax code, due<issue, duplicate).
- review: a human must look, but may approve (printed-total mismatch,
  line arithmetic mismatch, low confidence, handwriting flags).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

from app.config import settings
from app.core.statuses import ValidationStatus
from app.services.supplier_service import match_partner

# Offline fallback ONLY: the rates the Accounting API currently publishes.
# At validation/registration time the table is built from the API's
# GET /tax-codes response (rates_from_api) so a new code published by the
# API works without a code change; this constant covers the API being
# unreachable at a composition edge (e.g. approve with no gateway).
TAX_RATES = {"T10": 0.10, "T08": 0.08}


def rates_from_api(tax_code_rows: list[dict]) -> dict[str, float]:
    """Build the {code: rate} table from GET /tax-codes rows
    ([{tax_code, rate, label}]); falls back to TAX_RATES when the API
    published no usable rates."""
    rates = {}
    for row in tax_code_rows or []:
        rate = row.get("rate")
        if row.get("tax_code") and isinstance(rate, (int, float)) \
                and not isinstance(rate, bool):
            rates[row["tax_code"]] = float(rate)
    return rates or dict(TAX_RATES)


def compute_totals(lines: list[dict], rates: dict[str, float] | None = None) -> dict:
    rates = rates if rates is not None else TAX_RATES
    subtotal = sum(int(l["amount"]) for l in lines)
    by_code: dict[str, int] = {}
    for l in lines:
        by_code[l["tax_code"]] = by_code.get(l["tax_code"], 0) + int(l["amount"])
    tax_by_code = {c: math.floor(a * rates[c]) for c, a in by_code.items() if c in rates}
    tax = sum(tax_by_code.values())
    return {"subtotal": subtotal, "tax_amount": tax, "total_amount": subtotal + tax,
            "tax_by_code": tax_by_code}


@dataclass
class ValidationResult:
    status: ValidationStatus = ValidationStatus.PASSED
    blocking: list[str] = field(default_factory=list)
    review_issues: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    computed: dict = field(default_factory=dict)
    partner_code: str | None = None
    matched_by: str | None = None
    match_candidates: list[str] = field(default_factory=list)
    # The subset of `blocking` attributable to partner matching, tracked
    # structurally (not by matching message text) so callers can lift
    # exactly those blocks when a reviewer confirms the partner.
    partner_blocking: list[str] = field(default_factory=list)

    def to_dict(self):
        return {"status": self.status, "blocking": self.blocking,
                "review_issues": self.review_issues, "warnings": self.warnings,
                "computed": self.computed, "partner_code": self.partner_code,
                "matched_by": self.matched_by,
                "partner_blocking": self.partner_blocking}


def validate(data: dict, partners: list[dict], tax_codes: set[str] | None = None,
             duplicate: bool = False,
             tax_rates: dict[str, float] | None = None) -> ValidationResult:
    r = ValidationResult()
    rates = tax_rates if tax_rates else TAX_RATES
    tax_codes = tax_codes or set(rates)
    lines = data.get("lines") or []

    for f in ("supplier_name", "invoice_number", "issue_date", "due_date"):
        if not data.get(f):
            r.blocking.append(f"Missing required field: {f}")
    if not lines:
        r.blocking.append("No line items extracted.")
    for f in ("subtotal", "tax_amount", "total_amount"):
        if data.get(f) is None and not lines:
            r.blocking.append(f"Missing required field: {f}")

    # dates
    issue = due = None
    for f in ("issue_date", "due_date"):
        if data.get(f):
            try:
                d = date.fromisoformat(data[f])
                if f == "issue_date":
                    issue = d
                else:
                    due = d
            except ValueError:
                r.blocking.append(f"{f} is not a valid YYYY-MM-DD date: {data[f]!r}")
    if issue and due and due < issue:
        r.blocking.append("Due date is before the issue date.")
    if data.get("currency") not in (None, "JPY"):
        r.blocking.append(f"Unsupported currency: {data.get('currency')} (JPY only)")

    # lines + amounts
    for i, line in enumerate(lines, start=1):
        if not isinstance(line.get("amount"), int) or isinstance(line.get("amount"), bool):
            r.blocking.append(f"Line {i}: amount must be an integer JPY value.")
        if line.get("tax_code") not in tax_codes:
            r.blocking.append(f"Line {i}: unknown tax code {line.get('tax_code')!r}.")
        if line.get("quantity") is not None and line.get("unit_price") is not None \
                and isinstance(line.get("amount"), int):
            expected = line["quantity"] * line["unit_price"]
            if expected != line["amount"]:
                r.review_issues.append(
                    f"Line {i} ({line.get('description')}): quantity x unit_price = "
                    f"{expected:,} but amount is {line['amount']:,}.")
    if lines and all(isinstance(l.get("amount"), int) and l.get("tax_code") in rates for l in lines):
        r.computed = compute_totals(lines, rates)
        printed = {"subtotal": data.get("subtotal"), "tax_amount": data.get("tax_amount"),
                   "total_amount": data.get("total_amount")}
        for key, val in printed.items():
            if val is not None and val != r.computed[key]:
                r.review_issues.append(
                    f"Printed {key} is {val:,} but the lines recompute to "
                    f"{r.computed[key]:,} (difference {val - r.computed[key]:+,} yen).")

    # supplier
    match = match_partner(data.get("supplier_name") or "", data.get("registration_no"), partners)
    r.partner_code, r.matched_by, r.match_candidates = (
        match["partner_code"], match["matched_by"], match["candidates"])
    if match["partner_code"] is None:
        if match["candidates"]:
            r.review_issues.append(
                f"Supplier match is only a suggestion ({', '.join(match['candidates'])}); "
                "a human must confirm the partner.")
            # Unconfirmed suggestion still cannot register: treat as blocking
            # until a reviewer sets partner_code explicitly.
            msg = "Supplier not confirmed in partner master (suggestion only)."
        else:
            msg = ("Supplier is not in the partner master (no match by registration "
                   "number, name or alias). Registration would fail with PARTNER_NOT_FOUND.")
        r.blocking.append(msg)
        r.partner_blocking.append(msg)

    if duplicate:
        r.blocking.append(
            f"Duplicate: invoice {data.get('invoice_number')} for partner "
            f"{r.partner_code} is already registered.")

    # confidence routing — never overrides the deterministic checks above
    conf = data.get("critical_confidence", data.get("confidence"))
    if isinstance(conf, (int, float)):
        if conf < settings.confidence_review_floor:
            r.review_issues.append(f"Critical-field confidence {conf:.2f} is below "
                                   f"{settings.confidence_review_floor}: mandatory human review.")
        elif conf < settings.confidence_auto:
            r.warnings.append(f"Confidence {conf:.2f}: human review recommended.")
    for note in data.get("handwriting_notes") or []:
        r.warnings.append(f"Handwriting flagged (never merged into data): {note}")

    if r.blocking:
        r.status = ValidationStatus.FAILED
    elif r.review_issues or r.warnings:
        r.status = ValidationStatus.NEEDS_REVIEW
    return r
