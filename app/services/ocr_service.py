"""OCR/vision preparation: decides what a document needs.
Text-layer PDFs are read locally (no LLM cost, no hallucination surface);
everything else is prepared as page images for the Gemini vision path."""
from pathlib import Path

from app.services import document_service


def prepare(path: Path) -> dict:
    """Return {kind: 'text'|'images', text, images:[(bytes, mime)]}"""
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".pdf":
        text = document_service.extract_pdf_text(path)
        if len(text) >= document_service.MIN_TEXT_CHARS:
            return {"kind": "text", "text": text, "images": []}
        pages = document_service.render_pdf_pages(path)
        return {"kind": "images", "text": "", "images": [(p, "image/png") for p in pages]}
    data = document_service.load_image_bytes(path)
    return {"kind": "images", "text": "", "images": [(data, "image/png")]}
