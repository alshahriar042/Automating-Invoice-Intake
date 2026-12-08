"""Extraction tests: PDF text, scanned/image handling, AI schema validation,
malformed-JSON handling, Japanese dates."""
from pathlib import Path

import pytest

from app.core.exceptions import ExtractionError
from app.integrations.gemini_client import GeminiClient, parse_llm_json
from app.schemas.extraction import ExtractionResult
from app.services import ai_extraction_service, document_service, ocr_service
from app.services.dates_jp import to_iso

ROOT = Path(__file__).resolve().parent.parent


def test_pdf_text_extraction_invoice_01():
    text = document_service.extract_pdf_text(ROOT / "invoices" / "invoice_01.pdf")
    assert len(text) > 100
    prepared = ocr_service.prepare(ROOT / "invoices" / "invoice_01.pdf")
    assert prepared["kind"] == "text"


def test_scanned_pdf_invoice_09_goes_to_images():
    prepared = ocr_service.prepare(ROOT / "invoices" / "invoice_09.pdf")
    assert prepared["kind"] == "images" and len(prepared["images"]) >= 1


def test_image_invoice_preprocessing():
    prepared = ocr_service.prepare(ROOT / "invoices" / "invoice_04.jpg")
    assert prepared["kind"] == "images"
    data, mime = prepared["images"][0]
    assert len(data) > 1000 and mime == "image/png"


def test_corrupt_pdf_rejected(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf at all")
    with pytest.raises(Exception):
        document_service.extract_pdf_text(bad)


def test_schema_validation_accepts_verified_cache_shape():
    result = ai_extraction_service.extract(ROOT / "invoices" / "invoice_01.pdf")
    assert isinstance(result, ExtractionResult)
    assert result.invoice_number == "YM-2026-0107"
    assert result.lines and result.lines[0].tax_code == "T10"


def test_schema_validation_rejects_bad_line_amount():
    with pytest.raises(Exception):
        ExtractionResult(supplier_name="x", lines=[{"description": "a", "amount": "not-an-int"}])


def test_malformed_llm_json_raises():
    with pytest.raises(ExtractionError):
        parse_llm_json("Sure! Here is the invoice: no json at all")
    with pytest.raises(ExtractionError):
        parse_llm_json('{"supplier_name": broken')


def test_llm_json_with_code_fences_parses():
    data = parse_llm_json('```json\n{"supplier_name": "x"}\n```')
    assert data["supplier_name"] == "x"


def test_gemini_retry_then_failure(monkeypatch):
    client = GeminiClient(api_key="test-key")
    calls = {"n": 0}

    def bad_call(parts):
        calls["n"] += 1
        return "not json"

    monkeypatch.setattr(client, "_call", bad_call)
    with pytest.raises(ExtractionError):
        client.extract(text="hello")
    assert calls["n"] == 2  # one controlled retry, then failure


def test_gemini_requires_key():
    client = GeminiClient(api_key="")
    with pytest.raises(ExtractionError):
        client.extract(text="hello")


def test_reiwa_dates():
    assert to_iso("令和8年2月5日") == "2026-02-05"
    assert to_iso("令和8年3月31日") == "2026-03-31"
    assert to_iso("2026年1月7日") == "2026-01-07"
    assert to_iso("2026/01/18") == "2026-01-18"
    with pytest.raises(ValueError):
        to_iso("not a date")


def test_extraction_cache_invoice_11_dates_normalised():
    result = ai_extraction_service.extract(ROOT / "invoices" / "invoice_11.jpg")
    assert result.issue_date == "2026-02-05" and result.due_date == "2026-03-31"


def test_cache_not_served_to_a_different_file_with_same_name(tmp_path):
    from app.services.ai_extraction_service import CacheExtractionProvider
    from app.config import settings
    fake = tmp_path / "invoice_04.jpg"
    fake.write_bytes(b"not the real sample")
    assert CacheExtractionProvider().try_extract(fake, "invoice_04") is None
    real = settings.extraction_cache_dir.parent.parent / "invoices" / "invoice_04.jpg"
    assert CacheExtractionProvider().try_extract(real, "invoice_04") is not None
