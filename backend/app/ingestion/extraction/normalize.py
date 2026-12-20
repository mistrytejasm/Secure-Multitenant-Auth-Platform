"""Text normalization that cleans without destroying meaning.

Rules (each one is deliberately conservative):

1. **Unicode NFC**, not NFKC. NFC only merges equivalent encodings of the
   same character (``e`` + combining accent -> ``é``; Devanagari nukta forms).
   NFKC would also rewrite ``²`` -> ``2``, ``ﬁ`` -> ``fi`` and full-width CJK
   punctuation, which changes meaning in formulas and East-Asian text.
   The one exception: the seven Latin **typographic ligatures** U+FB00-FB06
   (``ﬀ ﬁ ﬂ ﬃ ﬄ ﬅ ﬆ``) are expanded to plain letters. They are pure
   presentation forms that PDF generators emit; left in, "oﬃce" never matches
   a search for "office" (found by the v1 evaluation).
2. Remove control characters except newline/tab; drop zero-width spaces and
   soft hyphens - but **keep ZWJ/ZWNJ** (U+200D/U+200C), which are meaningful
   in Indic and Persian scripts.
3. Collapse runs of spaces inside a line; keep line breaks. ``code`` and
   ``table`` blocks keep their internal whitespace untouched.
4. Re-join words hyphenated across PDF line breaks (``infor-\\nmation``)
   only when both sides are lowercase letters.
5. Repeated page headers/footers: a line that appears at the top or bottom of
   at least 3 pages and at least half of all pages (digits ignored, so "Page 3
   of 9" matches "Page 4 of 9") is page furniture. The **first** occurrence is
   kept (typed ``header``/``footer``), later copies are dropped and counted.
6. Exact consecutive duplicate paragraphs (≥ 40 chars) are dropped once -
   typical of PDFs with overlaid text layers.
"""

import re
import unicodedata
from collections import Counter

from app.ingestion.extraction.base import Block, ExtractedDocument

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_INVISIBLE = re.compile(r"[​­﻿⁠]")  # ZWSP, soft hyphen, BOM, word joiner
_SPACES = re.compile(r"[ \t 　]+")
_HYPHEN_BREAK = re.compile(r"(?<=[a-z])-\n(?=[a-z])")
_DIGITS = re.compile(r"\d+")
_LIGATURES = str.maketrans({"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi",
                            "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st"})


def normalize_text(text: str, preserve_whitespace: bool = False) -> str:
    """Normalize one string according to rules 1-4."""
    t = unicodedata.normalize("NFC", text).translate(_LIGATURES)
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    t = _CONTROL.sub("", t)
    t = _INVISIBLE.sub("", t)
    if preserve_whitespace:
        return t.strip("\n")
    t = _HYPHEN_BREAK.sub("", t)
    lines = [_SPACES.sub(" ", line).strip() for line in t.split("\n")]
    # Collapse 3+ blank lines to one blank line.
    out: list[str] = []
    for line in lines:
        if line == "" and out and out[-1] == "":
            continue
        out.append(line)
    return "\n".join(out).strip()


def _furniture_key(text: str) -> str:
    return _DIGITS.sub("#", text.strip().lower())


def normalize_document(doc: ExtractedDocument) -> ExtractedDocument:
    """Apply all rules to an extracted document; returns the same object, mutated.

    Records what was removed in ``doc.metadata["normalization"]`` so the
    cleanup is auditable.
    """
    # 1-4: per-block text normalization
    cleaned: list[Block] = []
    for b in doc.blocks:
        b.text = normalize_text(b.text, preserve_whitespace=b.type in ("code", "table"))
        if b.rows is not None:
            b.rows = [[normalize_text(c or "") for c in row] for row in b.rows]
        if b.text:
            cleaned.append(b)

    # 5: repeated headers/footers (only meaningful for paged formats with >= 3 pages)
    dropped_furniture = 0
    if doc.page_count and doc.page_count >= 3:
        by_page: dict[int, list[Block]] = {}
        for b in cleaned:
            if b.page is not None:
                by_page.setdefault(b.page, []).append(b)
        edge_counts: Counter[str] = Counter()
        for blocks in by_page.values():
            edges = {_furniture_key(blocks[0].text), _furniture_key(blocks[-1].text)}
            edge_counts.update(k for k in edges if 0 < len(k) <= 120)
        threshold = max(3, doc.page_count // 2)
        furniture = {k for k, n in edge_counts.items() if n >= threshold}
        if furniture:
            seen: set[str] = set()
            kept: list[Block] = []
            for b in cleaned:
                key = _furniture_key(b.text)
                blocks = by_page.get(b.page or -1, [])
                at_edge = bool(blocks) and (b is blocks[0] or b is blocks[-1])
                if key in furniture and at_edge and b.type not in ("table", "heading"):
                    if key in seen:
                        dropped_furniture += 1
                        continue
                    seen.add(key)
                    b.type = "header" if b is blocks[0] else "footer"
                kept.append(b)
            cleaned = kept

    # 6: consecutive exact duplicates
    dropped_dupes = 0
    deduped: list[Block] = []
    for b in cleaned:
        if (
            deduped
            and b.type == "paragraph"
            and deduped[-1].type == "paragraph"
            and len(b.text) >= 40
            and b.text == deduped[-1].text
        ):
            dropped_dupes += 1
            continue
        deduped.append(b)

    # Empty pages (no blocks at all) are recorded, not silently ignored.
    empty_pages: list[int] = []
    if doc.page_count:
        pages_with_text = {b.page for b in deduped if b.page is not None}
        empty_pages = [p for p in range(1, doc.page_count + 1) if p not in pages_with_text]

    doc.blocks = deduped
    doc.metadata["normalization"] = {
        "dropped_repeated_header_footer_lines": dropped_furniture,
        "dropped_duplicate_paragraphs": dropped_dupes,
        "empty_pages": empty_pages,
    }
    return doc
