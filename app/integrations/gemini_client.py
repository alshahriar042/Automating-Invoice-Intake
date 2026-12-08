"""Gemini vision client. Real API integration:
- API key ONLY from environment (settings), never hardcoded, never returned.
- Structured JSON output requested; malformed JSON gets ONE controlled
  retry, then ExtractionError — malformed data is never silently accepted.
"""
import base64
import json
import re

import httpx

from app.config import settings
from app.core.exceptions import ExtractionError

PROMPT = """You are reading a Japanese business invoice (請求書). Extract the data
EXACTLY as printed and return ONLY a JSON object with this shape:
{"supplier_name": str|null, "invoice_number": str|null, "issue_date": str|null,
 "due_date": str|null, "registration_no": str|null, "currency": "JPY",
 "lines": [{"description": str, "quantity": int|null, "unit": str,
            "unit_price": int|null, "amount": int, "tax_rate": int|null,
            "tax_code": "T10"|"T08", "confidence": float}],
 "subtotal": int|null, "tax_amount": int|null, "total_amount": int|null,
 "confidence": {"supplier_name": float, "invoice_number": float,
                "issue_date": float, "due_date": float, "total_amount": float},
 "warnings": [str], "missing_fields": [str], "handwriting_notes": [str]}
Rules: preserve the Japanese supplier name as printed; return dates AS PRINTED
(era dates like 令和8年2月5日 stay as printed — code converts them); never invent
missing values, use null; a △ amount is NEGATIVE; lump-sum lines (式) have null
quantity and unit_price; handwritten text is reported in handwriting_notes and
NEVER merged into the extracted data; flag ambiguous/unreadable values in warnings."""


def parse_llm_json(text: str) -> dict:
    """Extract and parse the JSON object from an LLM response."""
    if not text:
        raise ExtractionError("Empty LLM response")
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end < 0:
        raise ExtractionError("LLM response contained no JSON object")
    try:
        data = json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError as e:
        raise ExtractionError(f"Malformed JSON from LLM: {e}") from e
    if not isinstance(data, dict):
        raise ExtractionError("LLM JSON was not an object")
    return data


class GeminiClient:
    def __init__(self, api_key: str | None = None, model: str | None = None):
        self.api_key = api_key if api_key is not None else settings.gemini_api_key
        self.model = model or settings.gemini_model

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def _call(self, parts: list[dict]) -> str:
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
               f"{self.model}:generateContent")
        payload = {"contents": [{"parts": parts}],
                   "generationConfig": {"responseMimeType": "application/json",
                                        "temperature": 0}}
        try:
            with httpx.Client(timeout=90.0, trust_env=False) as c:
                # Key in a header, never the URL: URLs get logged by
                # proxies and tooling, headers do not.
                resp = c.post(url, headers={"x-goog-api-key": self.api_key},
                              json=payload)
        except httpx.TimeoutException as e:
            raise ExtractionError(f"Gemini API timeout: {e}") from e
        except httpx.HTTPError as e:
            raise ExtractionError(f"Gemini API unreachable: {e}") from e
        if resp.status_code == 429:
            raise ExtractionError("Gemini API rate limit (429)")
        if resp.status_code != 200:
            raise ExtractionError(f"Gemini API HTTP {resp.status_code}")
        try:
            return resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, ValueError) as e:
            raise ExtractionError(f"Unexpected Gemini response shape: {e}") from e

    def extract(self, text: str | None = None, image_bytes: bytes | None = None,
                mime_type: str = "image/jpeg") -> dict:
        if not self.configured:
            raise ExtractionError("GEMINI_API_KEY is not set")
        parts: list[dict] = [{"text": PROMPT}]
        if image_bytes:
            parts.append({"inline_data": {
                "mime_type": mime_type,
                "data": base64.b64encode(image_bytes).decode()}})
        if text:
            parts.append({"text": f"Document text:\n{text[:20000]}"})
        last_error = None
        for _attempt in range(2):  # one controlled retry on malformed JSON
            raw = self._call(parts)
            try:
                return parse_llm_json(raw)
            except ExtractionError as e:
                last_error = e
        raise ExtractionError(f"LLM returned malformed JSON after retry: {last_error}")
