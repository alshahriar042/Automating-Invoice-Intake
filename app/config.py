"""Application configuration. All secrets come from environment variables only."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Load the project .env (README documents it as THE config method).
# override=True: the project .env wins over stray OS-level variables —
# a stale/wrong GEMINI_API_KEY in the Windows user environment otherwise
# silently shadows the good key in .env and Gemini answers HTTP 401.
try:
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env", override=True)
except ImportError:  # python-dotenv missing: real env vars still work
    pass


class Settings:
    def __init__(self):
        self.app_name = "Invoice Intake Automation"
        self.database_url = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'storage' / 'invoice_intake.db'}")
        self.accounting_api_url = os.getenv("ACCOUNTING_API_URL", "http://localhost:8080").rstrip("/")
        # The fallback is the SUPPLIED MOCK's published demo key (also in
        # .env.example) so the demo runs with zero setup. It is not a real
        # credential — set ACCOUNTING_API_KEY in the environment for any
        # deployment beyond the local mock.
        self.accounting_api_key = os.getenv("ACCOUNTING_API_KEY", "demo-key-1234")
        self.gemini_api_key = os.getenv("GEMINI_API_KEY", "")
        self.gemini_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
        self.upload_dir = Path(os.getenv("UPLOAD_DIR", BASE_DIR / "storage" / "uploads"))
        self.extraction_cache_dir = Path(os.getenv("EXTRACTION_CACHE_DIR", BASE_DIR / "data" / "extracted"))
        self.max_upload_bytes = int(os.getenv("MAX_UPLOAD_BYTES", str(20 * 1024 * 1024)))
        # Confidence routing thresholds. Confidence NEVER
        # overrides a deterministic amount/supplier mismatch.
        self.confidence_auto = float(os.getenv("CONFIDENCE_AUTO", "0.95"))
        self.confidence_review_floor = float(os.getenv("CONFIDENCE_REVIEW_FLOOR", "0.80"))
        self.host = os.getenv("HOST", "127.0.0.1")
        self.port = int(os.getenv("PORT", "8000"))


settings = Settings()
