"""Plain text, Markdown and HTML extraction.

Encoding (multilingual): text files are not always UTF-8. A Hindi file saved
in UTF-16, a Chinese file in GB18030 or a Japanese file in Shift-JIS would
become garbage if decoded as UTF-8. :func:`decode_bytes` tries a BOM, then
strict UTF-8, then ``charset-normalizer`` detection - and records which
encoding was used. It never silently drops undecodable bytes: if nothing
decodes cleanly the file fails with a clear error instead.
"""

import re

from bs4 import BeautifulSoup, NavigableString, Tag
from charset_normalizer import from_bytes

from app.ingestion.extraction.base import (
    Block,
    ExtractedDocument,
    ExtractionError,
    SectionTracker,
    table_to_markdown,
)

_BOMS = ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16"))


def decode_bytes(data: bytes) -> tuple[str, str]:
    """Decode bytes to text. Returns ``(text, encoding)``.

    Raises:
        ExtractionError: binary content or an undetectable encoding.
    """
    for bom, enc in _BOMS:
        if data.startswith(bom):
            return data.decode(enc), enc
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    if b"\x00" in data[:4096]:
        raise ExtractionError("File looks binary, not text.", "invalid_text_encoding")
    best = from_bytes(data).best()
    if best is None:
        raise ExtractionError("Could not detect the text encoding.", "invalid_text_encoding")
    return str(best), best.encoding


# ----------------------------------------------------------------- plain text
def extract_txt(data: bytes) -> ExtractedDocument:
    """Paragraphs separated by blank lines; nothing else is inferred."""
    text, encoding = decode_bytes(data)
    blocks = [Block("paragraph", p.strip()) for p in re.split(r"\n\s*\n", text) if p.strip()]
    return ExtractedDocument(blocks=blocks, metadata={"encoding": encoding})


# ------------------------------------------------------------------ markdown
_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_MD_LIST = re.compile(r"^\s*([-*+]|\d+[.)])\s+")
_MD_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def extract_markdown(data: bytes) -> ExtractedDocument:
    """Parse Markdown with a small line grammar.

    Recognises ATX headings, fenced code (kept verbatim), pipe tables, lists and
    paragraphs. Front-matter is kept as a paragraph (it often holds the title).
    """
    text, encoding = decode_bytes(data)
    lines = text.replace("\r\n", "\n").split("\n")
    blocks: list[Block] = []
    sections = SectionTracker()
    buf: list[str] = []
    kind = "paragraph"

    def flush() -> None:
        nonlocal buf, kind
        content = "\n".join(buf).strip("\n")
        if content.strip():
            if kind == "table":
                rows = [
                    [c.strip() for c in ln.strip().strip("|").split("|")]
                    for ln in buf
                    if ln.strip() and not _MD_TABLE_SEP.match(ln)
                ]
                blocks.append(Block("table", table_to_markdown(rows), rows=rows, section_path=sections.path))
            else:
                blocks.append(Block(kind, content, section_path=sections.path))  # type: ignore[arg-type]
        buf, kind = [], "paragraph"

    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith(("```", "~~~")):
            flush()
            fence = line.strip()[:3]
            code = [line]
            i += 1
            while i < len(lines) and not lines[i].strip().startswith(fence):
                code.append(lines[i])
                i += 1
            if i < len(lines):
                code.append(lines[i])
            blocks.append(Block("code", "\n".join(code), section_path=sections.path))
            i += 1
            continue
        heading = _MD_HEADING.match(line)
        if heading:
            flush()
            level, title = len(heading.group(1)), heading.group(2)
            blocks.append(Block("heading", title, level=level, section_path=sections.heading(level, title)))
        elif not line.strip():
            flush()
        elif line.strip().startswith("|") or (kind == "table" and "|" in line):
            if kind != "table":
                flush()
                kind = "table"
            buf.append(line)
        elif _MD_LIST.match(line):
            if kind != "list":
                flush()
                kind = "list"
            buf.append(line)
        else:
            if kind == "table":
                flush()
            buf.append(line)
        i += 1
    flush()
    return ExtractedDocument(blocks=blocks, metadata={"encoding": encoding})


# ---------------------------------------------------------------------- html
_SKIP = {"script", "style", "noscript", "template", "svg", "iframe", "object", "head"}
_BLOCK_TEXT = {"p", "blockquote", "dd", "dt", "figcaption", "address", "summary", "caption"}


def extract_html(data: bytes) -> ExtractedDocument:
    """Walk the DOM in order, emitting headings, paragraphs, lists, tables, code.

    Scripts/styles are removed (never executed - BeautifulSoup only parses).
    Text sitting directly inside ``div``/``section``/``body`` without a ``<p>``
    is still captured, so loosely structured pages lose nothing.
    """
    text, encoding = decode_bytes(data)
    soup = BeautifulSoup(text, "lxml")
    for t in soup.find_all(_SKIP):
        t.decompose()
    title = soup.title.get_text(strip=True) if soup.title else None
    blocks: list[Block] = []
    sections = SectionTracker()

    def add(kind: str, content: str, **kw) -> None:
        content = content.strip()
        if content:
            blocks.append(Block(kind, content, section_path=sections.path, **kw))  # type: ignore[arg-type]

    def walk(node: Tag) -> None:
        loose: list[str] = []

        def flush_loose() -> None:
            if loose:
                add("paragraph", " ".join(s.strip() for s in loose if s.strip()))
                loose.clear()

        for child in node.children:
            if isinstance(child, NavigableString):
                if child.strip() and child.__class__.__name__ == "NavigableString":
                    loose.append(str(child))
                continue
            if not isinstance(child, Tag):
                continue
            name = child.name.lower()
            if name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                flush_loose()
                level = int(name[1])
                heading = child.get_text(" ", strip=True)
                if heading:
                    blocks.append(
                        Block("heading", heading, level=level, section_path=sections.heading(level, heading))
                    )
            elif name in _BLOCK_TEXT:
                flush_loose()
                add("paragraph", child.get_text(" ", strip=True))
            elif name in {"ul", "ol"}:
                flush_loose()
                items = [f"- {li.get_text(' ', strip=True)}" for li in child.find_all("li", recursive=False)]
                add("list", "\n".join(i for i in items if i.strip("- ")))
            elif name == "pre":
                flush_loose()
                add("code", child.get_text())
            elif name == "table":
                flush_loose()
                rows = [
                    [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
                    for tr in child.find_all("tr")
                ]
                rows = [r for r in rows if any(r)]
                if rows:
                    add("table", table_to_markdown(rows), rows=rows)
            elif name == "img":
                alt = (child.get("alt") or "").strip()
                if alt:
                    add("caption", f"Image: {alt}")
            elif name in {"br", "hr"}:
                continue
            elif name in {
                "span",
                "a",
                "strong",
                "em",
                "b",
                "i",
                "u",
                "code",
                "small",
                "sup",
                "sub",
                "mark",
                "label",
            }:
                loose.append(child.get_text(" ", strip=True))
            else:
                flush_loose()
                walk(child)
        flush_loose()

    walk(soup.body or soup)
    return ExtractedDocument(
        blocks=blocks, metadata={k: v for k, v in {"title": title, "encoding": encoding}.items() if v}
    )
