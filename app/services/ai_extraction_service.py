"""AI extraction, organised as an ordered provider chain.

Providers are candidates: each implements `try_extract(path, cache_key)`
and either returns a validated ExtractionResult, returns None to decline,
or raises ExtractionError when it was the right provider but failed.
ExtractionChain tries candidates in order and is the object callers depend
on (the ExtractionProvider protocol) — adding a provider means appending
one to the chain in `default_chain()`, never editing callers.

Candidates, in order:
1. CacheExtractionProvider — the verified extraction cache
   (data/extracted/*.json): extractions produced by a previous verified
   run and checked by a human against the source documents. This is a
   cache, NOT fabricated data: every file there corresponds to a real
   sample invoice and was verified field-by-field. It makes the pipeline
   replayable offline and without an API key.
2. GeminiExtractionProvider — the real Gemini vision/text API
   (integrations/gemini_client). Deterministic text-layer parsing is
   intentionally NOT a provider: when a PDF has a text layer and no
   cache/Gemini is available, extraction fails loudly rather than guessing.

Every candidate's output is validated against the strict ExtractionResult
schema. Dates are normalised by code (dates_jp), never trusted to the model.
"""
import hashlib
import json
from pathlib import Path

from app.config import settings
from app.core.exceptions import ExtractionError
from app.core.interfaces import ExtractionProvider
from app.integrations.gemini_client import GeminiClient
from app.schemas.extraction import ExtractionResult
from app.services import ocr_service
from app.services.dates_jp import safe_to_iso

TAX_CODE_BY_RATE = {10: "T10", 8: "T08"}


def normalise_extraction(raw: dict, method: str) -> ExtractionResult:
    """Map a raw provider payload onto the strict ExtractionResult schema."""
    lines = []
    for line in raw.get("lines") or []:
        line = dict(line)
        if not line.get("tax_code") and line.get("tax_rate") in TAX_CODE_BY_RATE:
            line["tax_code"] = TAX_CODE_BY_RATE[line["tax_rate"]]
        lines.append(line)
    data = {
        "supplier_name": raw.get("supplier_name") or raw.get("supplier_name_as_printed"),
        "invoice_number": raw.get("invoice_number"),
        "issue_date": safe_to_iso(raw.get("issue_date")),
        "due_date": safe_to_iso(raw.get("due_date")),
        "registration_no": raw.get("registration_no") or raw.get("supplier_registration_no"),
        "currency": raw.get("currency") or "JPY",
        "lines": lines,
        "subtotal": (raw.get("printed") or {}).get("subtotal", raw.get("subtotal")),
        "tax_amount": (raw.get("printed") or {}).get("tax_amount", raw.get("tax_amount")),
        "total_amount": (raw.get("printed") or {}).get("total_amount", raw.get("total_amount")),
        "confidence": raw.get("confidence") if isinstance(raw.get("confidence"), dict) else {},
        "overall_confidence": raw.get("confidence") if isinstance(raw.get("confidence"), (int, float)) else raw.get("overall_confidence"),
        "warnings": list(raw.get("warnings") or []),
        "missing_fields": list(raw.get("missing_fields") or []),
        "handwriting_notes": list(raw.get("handwriting_notes") or []),
        "method": method,
    }
    if raw.get("extraction_notes"):
        note = str(raw["extraction_notes"])
        if "handwriting" in note.lower() or "handwritten" in note.lower():
            data["handwriting_notes"].append(note)
    try:
        return ExtractionResult(**data)
    except Exception as e:
        raise ExtractionError(f"Extraction failed schema validation: {e}") from e


class CacheExtractionProvider:
    """Candidate 1: replay a previously verified extraction, if cached."""

    def __init__(self, cache_dir: Path | None = None):
        self.cache_dir = cache_dir if cache_dir is not None else settings.extraction_cache_dir

    def try_extract(self, path: Path, cache_key: str | None = None) -> ExtractionResult | None:
        cache_file = self.cache_dir / f"{cache_key or Path(path).stem}.json"
        if not cache_file.exists():
            return None
        raw = json.loads(cache_file.read_text(encoding="utf-8"))
        # The cache is keyed by filename, so bind it to the file's content:
        # a different document that happens to share the name must not
        # inherit someone else's verified extraction.
        expected = raw.get("source_sha256")
        if expected and hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected:
            return None
        return normalise_extraction(
            raw, f"verified-cache ({raw.get('extraction_method', 'previous verified run')})")


class GeminiExtractionProvider:
    """Candidate 2: live Gemini extraction (text layer or vision)."""

    def __init__(self, client: GeminiClient | None = None):
        self.client = client if client is not None else GeminiClient()

    def try_extract(self, path: Path, cache_key: str | None = None) -> ExtractionResult:
        if not self.client.configured:
            raise ExtractionError(
                "No verified extraction cache for this file and GEMINI_API_KEY is not set; "
                "cannot extract.")
        prepared = ocr_service.prepare(path)
        if prepared["kind"] == "text":
            raw = self.client.extract(text=prepared["text"])
            return normalise_extraction(raw, "gemini-text")
        # Vision: up to 3 pages are read. Lines accumulate across pages;
        # printed totals are adopted from the LAST page that carries them
        # (on multi-page invoices the totals sit on the final page — taking
        # page 1 only used to lose them silently, leaving validation with
        # nothing to compare against).
        raw = None
        for img, mime in prepared["images"][:3]:
            page_raw = self.client.extract(image_bytes=img, mime_type=mime)
            if raw is None:
                raw = page_raw
                continue
            raw["lines"] = (raw.get("lines") or []) + (page_raw.get("lines") or [])
            for key in ("subtotal", "tax_amount", "total_amount"):
                if page_raw.get(key) is not None:
                    raw[key] = page_raw[key]
            printed = page_raw.get("printed") or {}
            if printed:
                merged = dict(raw.get("printed") or {})
                merged.update({k: v for k, v in printed.items() if v is not None})
                raw["printed"] = merged
        return normalise_extraction(raw, "gemini-vision")


class ExtractionChain:
    """The ExtractionProvider callers use: candidates in order, first
    successful extraction wins; a candidate's ExtractionError propagates
    (it was the right provider and failed — never silently skipped)."""

    def __init__(self, providers: list):
        self.providers = list(providers)

    def extract(self, path: Path, cache_key: str | None = None) -> ExtractionResult:
        path = Path(path)
        for provider in self.providers:
            result = provider.try_extract(path, cache_key)
            if result is not None:
                return result
        raise ExtractionError(f"No extraction provider could extract {path.name}.")


def default_chain() -> ExtractionChain:
    """The production chain: verified cache first, then live Gemini."""
    return ExtractionChain([CacheExtractionProvider(), GeminiExtractionProvider()])


def extract(path: Path, use_cache: bool = True,
            cache_key: str | None = None) -> ExtractionResult:
    """Module-level convenience over the default chain (composition edge
    used by scripts and tests); application code injects the chain."""
    providers = [CacheExtractionProvider(), GeminiExtractionProvider()] if use_cache \
        else [GeminiExtractionProvider()]
    return ExtractionChain(providers).extract(path, cache_key)


# Structural guarantee: the chain satisfies the caller-facing protocol.
_: ExtractionProvider = ExtractionChain([])
