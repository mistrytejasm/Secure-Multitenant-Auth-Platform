"""PDF extraction with PyMuPDF, preserving pages, headings, lists and tables.

How it works, page by page
--------------------------
1. ``page.find_tables()`` locates tables; each becomes one ``table`` block with
   its rows (cells kept verbatim). Text spans inside a table's bounding box are
   skipped in step 2 so table text isn't duplicated as loose paragraphs.
2. ``page.get_text("dict", sort=True)`` gives text blocks -> lines -> spans
   with font size and flags. A first pass over the whole document finds the
   *body font size* (the size covering the most characters). A block becomes a
   **heading** when it is short and its font is noticeably larger than body
   text (or bold at body size and on a single line). Distinct heading sizes
   are ranked to assign levels 1..6.
3. Lines starting with bullets/numbers become ``list`` blocks.
4. Blocks and tables are merged in reading order (top-to-bottom by y).
5. **Scanned pages**: if a page has fewer than ``OCR_MIN_TEXT_CHARS_PER_PAGE``
   characters of real text, it is rendered at ``OCR_DPI`` and sent to the OCR
   provider. Large images on text pages (≥ 30% of the page) are OCR'd too, so
   text inside diagrams/screenshots is not lost.

PyMuPDF extracts the PDF's Unicode text layer, so any script with a proper
ToUnicode map (Hindi, Arabic, Chinese, ...) comes out as real characters.
"""

import logging
import re
import threading
from collections import Counter

import pymupdf

from app.core.config import settings
from app.ingestion.extraction.base import (
    Block,
    ExtractedDocument,
    ExtractionError,
    SectionTracker,
    table_to_markdown,
)
from app.ingestion.extraction.ocr import OcrEngine, ocr_text_to_blocks

logger = logging.getLogger(__name__)

# PyMuPDF (MuPDF) does not support concurrent use from several threads in one
# process. Production workers are prefork (one thread per process, so this
# lock is never contended); the threads pool used for local Windows
# development would otherwise parse PDFs concurrently.
PDF_LOCK = threading.RLock()

MAX_PDF_PAGES = 5000
HEADING_SIZE_RATIO = 1.15
MAX_HEADING_CHARS = 200
LARGE_IMAGE_AREA_RATIO = 0.30
_BULLETS = ("•", "◦", "▪", "‣", "●", "○", "■", "□", "–", "- ", "* ")


def _is_list_line(text: str) -> bool:
    s = text.lstrip()
    if s.startswith(_BULLETS):
        return True
    head = s.split(" ", 1)[0]
    return len(head) <= 4 and head[:-1].isdigit() and head[-1:] in (".", ")")


def _block_text_and_size(block: dict) -> tuple[str, float, bool, int]:
    """Join a text block's lines; return (text, avg font size, all-bold, line count)."""
    lines, sizes, bold_chars, total_chars = [], [], 0, 0
    for line in block.get("lines", []):
        spans = line.get("spans", [])
        text = "".join(s.get("text", "") for s in spans)
        if text.strip():
            lines.append(text)
        for s in spans:
            n = len(s.get("text", "").strip())
            sizes.extend([s.get("size", 0.0)] * max(n, 0))
            total_chars += n
            if s.get("flags", 0) & 16:  # bold flag
                bold_chars += n
    avg = sum(sizes) / len(sizes) if sizes else 0.0
    return "\n".join(lines), avg, total_chars > 0 and bold_chars / total_chars > 0.8, len(lines)


def _overlaps(bbox, rects) -> bool:
    x0, y0, x1, y1 = bbox
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return any(r.x0 <= cx <= r.x1 and r.y0 <= cy <= r.y1 for r in rects)


def extract_pdf(path: str, ocr: OcrEngine | None) -> ExtractedDocument:
    """Extract a PDF file into ordered, structured blocks.

    Args:
        path: local file path (workers download the object to a temp file first).
        ocr: OCR engine for scanned pages; ``None`` disables OCR (pages are then
            reported in ``warnings`` instead of silently dropped).

    Raises:
        ExtractionError: encrypted, corrupt, or too many pages (permanent).

    CPU-bound and blocking: call only from worker processes.
    """
    try:
        doc = pymupdf.open(path)
    except Exception as exc:
        raise ExtractionError(f"Corrupt or unreadable PDF ({type(exc).__name__}).", "corrupt_file") from None
    with doc:
        if doc.needs_pass:
            raise ExtractionError("PDF is password protected.", "encrypted_pdf")
        if doc.page_count > MAX_PDF_PAGES:
            raise ExtractionError(f"PDF has more than {MAX_PDF_PAGES} pages.", "too_many_pages")

        pages = [_page_layout(page) for page in doc]
        body_size = _body_font_size(pages)
        heading_levels = _heading_levels(pages, body_size)

        result = ExtractedDocument(blocks=[], page_count=doc.page_count)
        meta = doc.metadata or {}
        result.metadata = {
            k: v for k, v in {"title": meta.get("title"), "author": meta.get("author")}.items() if v
        }
        sections = SectionTracker()

        for page_no, (page, layout) in enumerate(zip(doc, pages, strict=True), start=1):
            native_chars = sum(len(t.strip()) for t, *_ in layout["texts"])
            if native_chars < settings.OCR_MIN_TEXT_CHARS_PER_PAGE and not layout["tables"]:
                _ocr_full_page(page, page_no, ocr, result, sections)
                continue

            items: list[tuple[float, Block]] = []
            for y0, rows in layout["tables"]:
                items.append((y0, Block("table", table_to_markdown(rows), page_no, rows=rows)))
            for text, size, bold, n_lines, y0 in layout["texts"]:
                level = heading_levels.get(round(size, 1))
                is_heading = (
                    len(text) <= MAX_HEADING_CHARS
                    and n_lines <= 3
                    and (
                        level is not None or (bold and n_lines == 1 and size >= body_size and len(text) < 120)
                    )
                )
                if is_heading:
                    items.append((y0, Block("heading", text.replace("\n", " "), page_no, level=level or 6)))
                elif all(_is_list_line(line) for line in text.split("\n") if line.strip()):
                    items.append((y0, Block("list", text, page_no)))
                else:
                    items.append((y0, Block("paragraph", text, page_no)))

            items.sort(key=lambda it: it[0])
            for _, block in items:
                if block.type == "heading":
                    block.section_path = sections.heading(block.level or 6, block.text)
                else:
                    block.section_path = sections.path
                result.blocks.append(block)

            _ocr_large_images(page, page_no, ocr, result, sections)
        return result


_CELL_HYPHEN = re.compile(r"(?<=[a-z])-\n(?=[a-z])")


def _unwrap_cell(cell: str | None) -> str:
    """Join the soft line wraps PyMuPDF reports inside a PDF table cell.

    A PDF has no "line break inside a cell" - only text that wrapped because
    the column is narrow. Keeping those breaks put ``<br>`` in the middle of
    phrases ("Bereavement<br>leave"), hurting both BM25 and embeddings.
    """
    if not cell:
        return ""
    return " ".join(_CELL_HYPHEN.sub("", cell).split())


def _page_layout(page) -> dict:
    """Tables and non-table text blocks (with font info) of one page."""
    tables, table_rects = [], []
    try:
        for t in page.find_tables().tables:
            rows = [[_unwrap_cell(c) for c in row] for row in t.extract()]
            if rows and any(any(c.strip() for c in r) for r in rows):
                tables.append((t.bbox[1], rows))
                table_rects.append(pymupdf.Rect(t.bbox))
    except Exception as exc:  # table detection is best-effort; text still extracted
        logger.debug("find_tables failed: %s", type(exc).__name__)
    texts = []
    for block in page.get_text("dict", sort=True).get("blocks", []):
        if block.get("type") != 0 or _overlaps(block["bbox"], table_rects):
            continue
        text, size, bold, n_lines = _block_text_and_size(block)
        if text.strip():
            texts.append((text, size, bold, n_lines, block["bbox"][1]))
    return {"tables": tables, "texts": texts}


def _body_font_size(pages: list[dict]) -> float:
    counts: Counter[float] = Counter()
    for layout in pages:
        for text, size, *_ in layout["texts"]:
            counts[round(size, 1)] += len(text)
    return counts.most_common(1)[0][0] if counts else 0.0


def _heading_levels(pages: list[dict], body: float) -> dict[float, int]:
    """Map font sizes clearly larger than body text to heading levels 1..6."""
    if body <= 0:
        return {}
    sizes = sorted(
        {
            round(size, 1)
            for layout in pages
            for text, size, _b, n_lines, _y in layout["texts"]
            if size >= body * HEADING_SIZE_RATIO and len(text) <= MAX_HEADING_CHARS and n_lines <= 3
        },
        reverse=True,
    )
    return {s: min(i + 1, 6) for i, s in enumerate(sizes)}


def _ocr_full_page(page, page_no: int, ocr: OcrEngine | None, result: ExtractedDocument, sections) -> None:
    if not page.get_images() and not page.get_text().strip():
        return  # genuinely blank page; recorded later as empty
    if ocr is None:
        result.warnings.append(f"page {page_no}: no text layer and OCR is disabled")
        return
    pix = page.get_pixmap(dpi=settings.OCR_DPI)
    text = ocr.image_to_text(pix.tobytes("png"))
    result.ocr_pages.append(page_no)
    for block in ocr_text_to_blocks(text, page_no):
        block.section_path = (
            sections.heading(block.level or 2, block.text) if block.type == "heading" else sections.path
        )
        result.blocks.append(block)


def _ocr_large_images(page, page_no: int, ocr: OcrEngine | None, result: ExtractedDocument, sections) -> None:
    if ocr is None:
        return
    page_area = abs(page.rect)
    for img in page.get_images(full=True):
        try:
            rects = page.get_image_rects(img[0])
        except Exception:  # noqa: S112  # nosec B112 - skip unreadable image refs
            continue
        for rect in rects:
            if page_area and abs(rect) / page_area >= LARGE_IMAGE_AREA_RATIO:
                pix = page.get_pixmap(dpi=settings.OCR_DPI, clip=rect)
                text = ocr.image_to_text(pix.tobytes("png")).strip()
                if len(text) >= settings.OCR_MIN_TEXT_CHARS_PER_PAGE:
                    result.blocks.append(
                        Block("caption", text, page_no, section_path=sections.path, source="ocr")
                    )
                    if page_no not in result.ocr_pages:
                        result.ocr_pages.append(page_no)
