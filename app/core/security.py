"""Security helpers. API keys are read from settings (env) and never returned
to clients or written into logs/responses."""
import secrets
from pathlib import Path

ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}


def unique_stored_name(original: str) -> str:
    ext = Path(original).suffix.lower()
    return f"{secrets.token_hex(8)}{ext}"
