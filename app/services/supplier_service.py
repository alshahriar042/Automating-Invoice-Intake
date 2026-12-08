"""Supplier matching against the accounting partner master.

Order, strongest evidence first: registration number → exact name → alias →
normalized-name containment (suggestion only) → fuzzy (suggestion only).
A fuzzy/normalized suggestion is NEVER auto-selected; ambiguous matches go
to human review. Adapted from the proven v1 partners.py.
"""
from __future__ import annotations

import difflib
import re

_LEGAL_FORMS = ("株式会社", "有限会社", "合同会社", "合資会社")


def normalize(name: str) -> str:
    text = re.sub(r"\s+", "", name or "")
    for form in _LEGAL_FORMS:
        text = text.replace(form, "")
    return text


def match_partner(supplier_name: str, registration_no: str | None, partners: list[dict]) -> dict:
    """Return {partner_code, matched_by, candidates, ambiguous}."""
    if registration_no:
        for p in partners:
            if p.get("registration_no") == str(registration_no).strip():
                return {"partner_code": p["partner_code"], "matched_by": "registration_no",
                        "candidates": [], "ambiguous": False}
    name = (supplier_name or "").strip()
    for p in partners:
        if name and name == p["name"]:
            return {"partner_code": p["partner_code"], "matched_by": "exact_name",
                    "candidates": [], "ambiguous": False}
    for p in partners:
        if name and name in p.get("aliases", []):
            return {"partner_code": p["partner_code"], "matched_by": "alias",
                    "candidates": [], "ambiguous": False}
    target = normalize(name)
    hints = [p["partner_code"] for p in partners
             if target and (target in normalize(p["name"]) or normalize(p["name"]) in target)]
    if not hints and name:
        scored = sorted(
            ((difflib.SequenceMatcher(None, target, normalize(p["name"])).ratio(), p["partner_code"])
             for p in partners), reverse=True)
        if scored and scored[0][0] >= 0.6:
            hints = [scored[0][1]]
    return {"partner_code": None, "matched_by": None, "candidates": hints,
            "ambiguous": len(hints) > 1}
