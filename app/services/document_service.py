"""Document handling: upload validation/storage, PDF text
extraction with PyMuPDF, scanned-PDF rendering, image preprocessing."""
from pathlib import Path

import fitz  # PyMuPDF
from PIL import Image, ImageOps
import io

from app.config import settings
from app.core.exceptions import AppError
from app.core.security import ALLOWED_EXTENSIONS, unique_stored_name

MIN_TEXT_CHARS = 40  # below this a PDF is treated as scanned


def save_upload(filename: str, data: bytes) -> Path:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise AppError(f"Unsupported file type: {ext}", "UNSUPPORTED_FILE")
    if not data:
        raise AppError("Empty file", "EMPTY_FILE")
    if len(data) > settings.max_upload_bytes:
        raise AppError(f"File exceeds {settings.max_upload_bytes} bytes", "FILE_TOO_LARGE")
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    stored = settings.upload_dir / unique_stored_name(filename)
    stored.write_bytes(data)
    return stored


def find_original(invoice) -> Path | None:
    """Locate the preserved original file for preview/download: the stored
    upload copy first, then the sample invoices folder (seeded records)."""
    path = settings.upload_dir / invoice.stored_filename
    if path.exists():
        return path
    path = (Path(__file__).resolve().parent.parent.parent
            / "invoices" / invoice.original_filename)
    return path if path.exists() else None


def extract_pdf_text(path: Path) -> str:
    try:
        with fitz.open(path) as doc:
            return "\n".join(page.get_text() for page in doc).strip()
    except Exception as e:
        raise AppError(f"Corrupted or unreadable PDF: {e}", "CORRUPT_PDF") from e


def render_pdf_pages(path: Path, dpi: int = 200) -> list[bytes]:
    try:
        with fitz.open(path) as doc:
            return [page.get_pixmap(dpi=dpi).tobytes("png") for page in doc]
    except Exception as e:
        raise AppError(f"Could not render PDF pages: {e}", "CORRUPT_PDF") from e


def preprocess_image(data: bytes) -> bytes:
    """Orientation correction + grayscale contrast normalisation."""
    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)
        img = img.convert("L")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception as e:
        raise AppError(f"Unsupported or corrupted image: {e}", "CORRUPT_IMAGE") from e


def load_image_bytes(path: Path) -> bytes:
    return preprocess_image(Path(path).read_bytes())
