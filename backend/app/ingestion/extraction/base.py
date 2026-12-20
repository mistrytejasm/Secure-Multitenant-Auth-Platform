"""The structure-preserving document model every extractor produces.

Why a block model instead of "one big string"
---------------------------------------------
Flattening a document to plain text throws away exactly what retrieval and
citations need: which heading a sentence belongs to, which page it was on, and
which cells belong to which table row. Every extractor therefore emits an
ordered list of :class:`Block` objects:

    heading   - level 1..6, updates the section path
    paragraph - running text
    list      - list items (one block per list, items joined by newlines)
    table     - rendered as a Markdown table; rows never split mid-row later
    code      - preformatted text, whitespace preserved
    caption   - figure/table captions, image alt text
    header/footer - page furniture (kept, flagged, de-duplicated)

Each block carries the page number (1-based, ``None`` for formats without
pages) and the *section path* - the chain of headings above it, e.g.
``["Employee Handbook", "Leave Policy", "Sick Leave"]``.

"No information loss" is checked, not assumed: :func:`text_fingerprint`
yields the source's characters (minus whitespace) and the pipeline compares
it with the chunks it produced (see ``chunking.coverage_ratio``).
"""

import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Literal

BlockType = Literal["heading", "paragraph", "list", "table", "code", "caption", "header", "footer"]


@dataclass
class Block:
    """One structural unit of a document."""

    type: BlockType
    text: str
    page: int | None = None
    level: int | None = None  # headings only
    section_path: list[str] = field(default_factory=list)
    # Tables keep their rows so the chunker can split by row and repeat the header.
    rows: list[list[str]] | None = None
    source: str = "text"  # "text" (native text layer) or "ocr"
    language: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Block":
        return cls(**d)


@dataclass
class ExtractedDocument:
    """Result of extraction: ordered blocks plus document-level metadata."""

    blocks: list[Block]
    page_count: int | None = None
    ocr_pages: list[int] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)  # title, author, encoding, ...
    warnings: list[str] = field(default_factory=list)

    @property
    def text_chars(self) -> int:
        return sum(len(b.text) for b in self.blocks)

    def to_dict(self) -> dict:
        return {
            "blocks": [b.to_dict() for b in self.blocks],
            "page_count": self.page_count,
            "ocr_pages": self.ocr_pages,
            "metadata": self.metadata,
            "warnings": self.warnings,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "ExtractedDocument":
        return cls(
            blocks=[Block.from_dict(b) for b in d["blocks"]],
            page_count=d.get("page_count"),
            ocr_pages=d.get("ocr_pages", []),
            metadata=d.get("metadata", {}),
            warnings=d.get("warnings", []),
        )


class ExtractionError(Exception):
    """The file could not be parsed. ``permanent`` errors are not retried."""

    def __init__(self, message: str, code: str = "extraction_failed", permanent: bool = True):
        super().__init__(message)
        self.code = code
        self.permanent = permanent


def table_to_markdown(rows: list[list[str]]) -> str:
    """Render rows as a Markdown table (first row = header).

    Cell text is kept verbatim except that ``|`` and newlines are escaped so
    the table stays one-row-per-line. Ragged rows are padded, never truncated.
    """
    if not rows:
        return ""
    width = max(len(r) for r in rows)

    def cell(v: str | None) -> str:
        return (v or "").replace("|", "\\|").replace("\r", " ").replace("\n", "<br>").strip()

    norm = [[cell(c) for c in r] + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(norm[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
    lines += ["| " + " | ".join(r) + " |" for r in norm[1:]]
    return "\n".join(lines)


def text_fingerprint(text: str) -> str:
    """Characters that must survive extraction->chunking: NFC, no whitespace.

    Used by the coverage check. Whitespace and Markdown table pipes are
    excluded because chunking legitimately re-flows them.
    """
    t = unicodedata.normalize("NFC", text)
    return "".join(ch for ch in t if not ch.isspace() and ch not in "|")


class SectionTracker:
    """Maintains the heading stack while walking a document in order."""

    def __init__(self) -> None:
        self._stack: list[tuple[int, str]] = []

    def heading(self, level: int, title: str) -> list[str]:
        """Register a heading and return the path *including* it."""
        while self._stack and self._stack[-1][0] >= level:
            self._stack.pop()
        self._stack.append((level, title.strip()))
        return self.path

    @property
    def path(self) -> list[str]:
        return [t for _, t in self._stack]
