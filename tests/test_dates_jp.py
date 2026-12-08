"""Japanese era-date conversion beyond Reiwa (review test gap):
Heisei, Showa, gannen (year 1), and invalid calendar dates."""
import pytest

from app.services.dates_jp import safe_to_iso, to_iso


def test_heisei_date():
    assert to_iso("平成31年4月30日") == "2019-04-30"  # last day of Heisei


def test_showa_date():
    assert to_iso("昭和64年1月7日") == "1989-01-07"


def test_gannen_year_one():
    assert to_iso("令和元年5月1日") == "2019-05-01"  # first day of Reiwa
    assert to_iso("平成元年1月8日") == "1989-01-08"


def test_invalid_calendar_date_is_rejected_not_guessed():
    with pytest.raises(ValueError):
        to_iso("令和8年2月30日")  # February 30 does not exist
    assert safe_to_iso("令和8年2月30日") is None
