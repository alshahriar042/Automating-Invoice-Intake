"""Multi-page vision extraction: lines accumulate across pages and the
printed totals come from the last page that carries them (L9 — page 1
only used to lose the totals of multi-page scans)."""
from pathlib import Path

from app.services import ai_extraction_service, ocr_service


class FakeGemini:
    configured = True

    def __init__(self, pages):
        self.pages = list(pages)

    def extract(self, text=None, image_bytes=None, mime_type="image/jpeg"):
        return self.pages.pop(0)


def test_vision_merges_lines_and_takes_totals_from_last_page(monkeypatch, tmp_path):
    page1 = {"supplier_name": "株式会社山田製作所", "invoice_number": "M-1",
             "issue_date": "2026-01-07", "due_date": "2026-02-28",
             "lines": [{"description": "A", "quantity": 1, "unit": "式",
                        "unit_price": None, "amount": 1000, "tax_code": "T10"}],
             "confidence": 0.95}
    page2 = {"lines": [{"description": "B", "quantity": 1, "unit": "式",
                        "unit_price": None, "amount": 1000, "tax_code": "T10"}],
             "subtotal": 2000, "tax_amount": 200, "total_amount": 2200,
             "confidence": 0.95}
    monkeypatch.setattr(ocr_service, "prepare",
                        lambda p: {"kind": "images",
                                   "images": [(b"p1", "image/png"), (b"p2", "image/png")]})
    provider = ai_extraction_service.GeminiExtractionProvider(
        client=FakeGemini([page1, page2]))
    result = provider.try_extract(Path(tmp_path / "scan.pdf"))
    assert [l.description for l in result.lines] == ["A", "B"]
    assert result.subtotal == 2000
    assert result.tax_amount == 200
    assert result.total_amount == 2200
