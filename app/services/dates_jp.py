"""Japanese date handling (adapted from the proven v1 module).

Suppliers write dates three ways: 2026年1月7日, 2026/01/18, and era dates
令和8年2月5日 (Reiwa 8 = 2026). The accounting API accepts only YYYY-MM-DD,
so conversion is deterministic code, never the LLM's job.
"""
from __future__ import annotations

import re
from datetime import date

_ERAS = {"令和": 2018, "平成": 1988, "昭和": 1925, "R": 2018, "H": 1988, "S": 1925}
_ERA_RE = re.compile(r"(令和|平成|昭和|R|H|S)\s*(\d{1,2}|元)\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?")
_JP_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?")
_SLASH_RE = re.compile(r"(\d{4})[/\-](\d{1,2})[/\-](\d{1,2})")
_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def to_iso(raw) -> str:
    if raw is None:
        raise ValueError("missing date")
    text = str(raw).strip()
    if _ISO_RE.match(text):
        date.fromisoformat(text)
        return text
    m = _ERA_RE.search(text)
    if m:
        era, year_raw, month, day = m.groups()
        year = _ERAS[era] + (1 if year_raw == "元" else int(year_raw))
        return date(year, int(month), int(day)).isoformat()
    for pattern in (_JP_RE, _SLASH_RE):
        m = pattern.search(text)
        if m:
            y, mo, d = (int(g) for g in m.groups())
            return date(y, mo, d).isoformat()
    raise ValueError(f"unrecognised date format: {raw!r}")


def safe_to_iso(raw):
    try:
        return to_iso(raw)
    except (ValueError, TypeError):
        return None
