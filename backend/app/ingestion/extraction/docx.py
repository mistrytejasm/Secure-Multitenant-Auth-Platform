"""DOCX extraction with python-docx, walking the body in document order.

``document.paragraphs`` and ``document.tables`` are two separate lists, so
using them loses the order of tables relative to text. Instead we iterate the
raw body XML children (``w:p`` paragraphs, ``w:tbl`` tables) in order.

Preserved:
* headings (``Heading 1..9`` / ``Title`` styles, or outline level) -> section path
* list paragraphs (numbering properties or a ``List`` style) -> list blocks
* tables -> rows (merged cells de-duplicated, nested tables flattened into the cell)
* text in hyperlinks and text boxes (we read every ``w:t`` node, skipping the
  ``mc:Fallback`` duplicate Word writes for compatibility)
* page headers/footers (once each) and footnotes/endnotes (appended at the end,
  marked as captions so they are searchable but clearly secondary)

DOCX has no fixed pages, so ``page`` is ``None``; citations use section paths.
"""

import re
import zipfile

from docx import Document as load_docx
from lxml import etree

from app.ingestion.extraction.base import (
    Block,
    ExtractedDocument,
    ExtractionError,
    SectionTracker,
    table_to_markdown,
)

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
}
_TEXT_XPATH = etree.XPath(".//w:t[not(ancestor::mc:Fallback)] | .//w:tab | .//w:br", namespaces=NS)
_HEADING_STYLE = re.compile(r"^(heading|überschrift|titre|título|标题)\s*(\d)", re.IGNORECASE)


def _element_text(el) -> str:
    parts = []
    for node in _TEXT_XPATH(el):
        tag = etree.QName(node).localname
        parts.append(node.text or "" if tag == "t" else ("\t" if tag == "tab" else "\n"))
    return "".join(parts)


def _heading_level(paragraph) -> int | None:
    style = (paragraph.style.name if paragraph.style is not None else "") or ""
    if style.lower() == "title":
        return 1
    m = _HEADING_STYLE.match(style)
    if m:
        return min(int(m.group(2)), 6)
    outline = paragraph._p.find(".//w:pPr/w:outlineLvl", NS)
    if outline is not None:
        return min(int(outline.get(f"{{{NS['w']}}}val", "0")) + 1, 6)
    return None


def _is_list(paragraph) -> bool:
    if paragraph._p.find(".//w:pPr/w:numPr", NS) is not None:
        return True
    style = (paragraph.style.name if paragraph.style is not None else "") or ""
    return "list" in style.lower()


def _table_rows(table) -> list[list[str]]:
    rows = []
    for row in table.rows:
        cells, seen = [], set()
        for cell in row.cells:
            if id(cell._tc) in seen:  # horizontally merged cell repeats the same _tc
                continue
            seen.add(id(cell._tc))
            cells.append(_element_text(cell._tc).strip())
        rows.append(cells)
    return rows


def _notes_text(path: str) -> list[str]:
    """Footnote/endnote texts read directly from the package XML."""
    notes = []
    with zipfile.ZipFile(path) as zf:
        for name in ("word/footnotes.xml", "word/endnotes.xml"):
            if name not in zf.namelist():
                continue
            root = etree.fromstring(zf.read(name))  # noqa: S320  # nosec B320 - lxml default parser, no DTD/network
            for note in root.findall("w:footnote", NS) + root.findall("w:endnote", NS):
                if note.get(f"{{{NS['w']}}}type") in ("separator", "continuationSeparator"):
                    continue
                text = _element_text(note).strip()
                if text:
                    notes.append(text)
    return notes


def extract_docx(path: str) -> ExtractedDocument:
    """Extract a .docx file into ordered blocks.

    Raises:
        ExtractionError: not a valid DOCX package (permanent).
    """
    try:
        document = load_docx(path)
    except Exception as exc:
        raise ExtractionError(f"Corrupt or unreadable DOCX ({type(exc).__name__}).", "corrupt_file") from None

    from docx.table import Table
    from docx.text.paragraph import Paragraph

    result = ExtractedDocument(blocks=[])
    props = document.core_properties
    result.metadata = {k: v for k, v in {"title": props.title, "author": props.author}.items() if v}
    sections = SectionTracker()

    # Page furniture first: one copy of each distinct header/footer text.
    seen_furniture: set[str] = set()
    for section in document.sections:
        for kind, part in (("header", section.header), ("footer", section.footer)):
            try:
                text = "\n".join(p.text for p in part.paragraphs).strip()
            except Exception:  # noqa: S112  # nosec B112 - linked-to-previous headers can be empty
                continue
            if text and text not in seen_furniture:
                seen_furniture.add(text)
                result.blocks.append(Block(kind, text))

    pending_list: list[str] = []

    def flush_list() -> None:
        if pending_list:
            result.blocks.append(Block("list", "\n".join(pending_list), section_path=sections.path))
            pending_list.clear()

    for child in document.element.body.iterchildren():
        tag = etree.QName(child).localname
        if tag == "p":
            para = Paragraph(child, document)
            text = _element_text(child).strip()
            if not text:
                continue
            level = _heading_level(para)
            if level is not None and len(text) <= 300:
                flush_list()
                heading_path = sections.heading(level, text)
                result.blocks.append(Block("heading", text, level=level, section_path=heading_path))
            elif _is_list(para):
                pending_list.append(f"- {text}")
            else:
                flush_list()
                result.blocks.append(Block("paragraph", text, section_path=sections.path))
        elif tag == "tbl":
            flush_list()
            rows = _table_rows(Table(child, document))
            if any(any(c for c in r) for r in rows):
                result.blocks.append(
                    Block("table", table_to_markdown(rows), rows=rows, section_path=sections.path)
                )
    flush_list()

    for note in _notes_text(path):
        result.blocks.append(Block("caption", f"Note: {note}", section_path=["Footnotes"]))
    return result
