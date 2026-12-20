"""Route a file to the right extractor, then normalize and label languages."""

import io
import zipfile

from PIL import Image

from app.ingestion.extraction.base import ExtractedDocument, ExtractionError
from app.ingestion.extraction.docx import extract_docx
from app.ingestion.extraction.language import detect_language, language_distribution
from app.ingestion.extraction.normalize import normalize_document
from app.ingestion.extraction.ocr import OcrEngine, ocr_text_to_blocks
from app.ingestion.extraction.pdf import PDF_LOCK, extract_pdf
from app.ingestion.extraction.text import extract_html, extract_markdown, extract_txt

MAX_IMAGE_PIXELS = 60_000_000  # decompression-bomb guard (~60 MP)


def _extract_image(path: str, ocr: OcrEngine | None) -> ExtractedDocument:
    if ocr is None:
        raise ExtractionError("Image files need OCR, which is disabled.", "ocr_unavailable", permanent=False)
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(path) as img:
            img.load()
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="PNG")
    except Image.DecompressionBombError:
        raise ExtractionError("Image is too large.", "image_too_large") from None
    except Exception as exc:
        raise ExtractionError(f"Unreadable image ({type(exc).__name__}).", "corrupt_file") from None
    text = ocr.image_to_text(buf.getvalue())
    return ExtractedDocument(blocks=ocr_text_to_blocks(text, 1), page_count=1, ocr_pages=[1])


def _check_docx_package(path: str) -> None:
    """A .docx is a ZIP; reject ZIPs that aren't Word documents and zip bombs."""
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            if "word/document.xml" not in names:
                raise ExtractionError("ZIP file is not a Word document.", "invalid_file_content")
            if sum(i.file_size for i in zf.infolist()) > 500 * 1024 * 1024:
                raise ExtractionError("Document expands to more than 500 MB.", "zip_bomb")
    except zipfile.BadZipFile:
        raise ExtractionError("Corrupt DOCX package.", "corrupt_file") from None


def extract_file(path: str, file_type: str, ocr: OcrEngine | None) -> ExtractedDocument:
    """Extract, normalize and language-tag one file.

    Args:
        path: local temp file path.
        file_type: key from ``FILE_TYPES`` (``pdf``, ``docx``, ...).
        ocr: OCR engine or ``None``.

    Returns:
        A normalized :class:`ExtractedDocument` whose blocks carry ``language``
        and whose ``metadata["languages"]`` holds the language distribution.

    Raises:
        ExtractionError: unsupported/corrupt/empty input.

    Blocking and CPU-heavy - workers only. Deterministic for the same input,
    so re-running after a crash yields identical output (idempotent).
    """
    if file_type == "pdf":
        with PDF_LOCK:
            doc = extract_pdf(path, ocr)
    elif file_type == "docx":
        _check_docx_package(path)
        doc = extract_docx(path)
    elif file_type in ("txt", "md", "html"):
        with open(path, "rb") as fh:
            data = fh.read()
        doc = {"txt": extract_txt, "md": extract_markdown, "html": extract_html}[file_type](data)
    elif file_type in ("png", "jpg", "tiff", "webp"):
        doc = _extract_image(path, ocr)
    else:
        raise ExtractionError(f"Unsupported file type: {file_type}", "unsupported_type")

    doc = normalize_document(doc)
    if not doc.blocks:
        raise ExtractionError("No text could be extracted from this document.", "empty_document")

    for block in doc.blocks:
        block.language = detect_language(block.text) if block.type not in ("table", "code") else None
    doc.metadata["languages"] = language_distribution(
        [b.text for b in doc.blocks if b.type not in ("table", "code")]
    )
    return doc
