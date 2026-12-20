"""Chunking: turn extracted blocks into retrievable chunks.

Why chunk at all: embedding models have an input limit and, more importantly,
one vector for a 40-page document averages away every specific fact. Small,
coherent chunks give precise retrieval; too small and they lose context.

Strategies (choose per knowledge base; ``structure`` is the default)
--------------------------------------------------------------------
``structure`` (default) - **structure-aware + token-aware**.
    Chunks never cross a section boundary (headings), small tables are kept
    whole, big tables are split *by rows with the header row repeated* in
    every piece, code blocks split on lines, and prose splits on sentence
    boundaries. Each chunk records its section path (every section it
    contains, see :func:`merged_section_path`) and pages.
``recursive`` - the classic "recursive character splitter" but measured in
    tokens: try paragraph breaks, then line breaks, then sentences, then
    words, then raw token windows. Ignores headings/tables (baseline).
``fixed`` - fixed windows of N tokens with M tokens overlap. Simplest
    baseline; cuts anywhere, including mid-sentence and mid-table.
``semantic`` - sentences are embedded and a new chunk starts where adjacent
    sentences are least similar (topic shift), within the token limit. Costs
    one embedding per sentence, so it's opt-in.

Overlap: the first ~``overlap_tokens`` of a chunk repeat the end of the
previous chunk (sentence-aligned in ``structure``/``recursive``), so a fact
that straddles a boundary is still retrievable from at least one chunk.
Overlap never crosses a section boundary and never duplicates table rows.

No information loss: the splitter is *span based* - units are slices that
exactly tile the source text - so every character of every block lands in at
least one chunk. :func:`coverage_ratio` measures this after chunking and the
pipeline stores the result on the document.
"""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from app.ingestion.extraction.base import Block, ExtractedDocument, table_to_markdown, text_fingerprint
from app.ingestion.extraction.language import detect_language
from app.ingestion.tokenizer import count_tokens, token_offsets

STRATEGIES = ("structure", "recursive", "fixed", "semantic")
MIN_CHUNK_TOKENS = 48  # tiny sections are merged forward within the same top-level section

# Sentence ends: Latin/Cyrillic/Greek punctuation followed by space, or
# CJK full stops, Devanagari danda (। ॥) and Arabic question mark, which may be
# followed directly by the next sentence without a space.
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+|(?<=[。！？।॥؟])\s*")
_CLAUSE_END = re.compile(r"(?<=[,;:，、；：])\s*")
_WORD = re.compile(r"\s+")


@dataclass
class Chunk:
    """A chunk ready to be stored and embedded."""

    ordinal: int
    content: str
    token_count: int
    section_path: list[str]
    page_start: int | None
    page_end: int | None
    block_types: list[str]
    language: str | None = None
    strategy: str = "structure"


@dataclass
class _Unit:
    """An indivisible piece of text (≤ max tokens) and the block it came from."""

    text: str
    tokens: int
    block: Block
    atomic: bool = False  # tables/table-row groups: never used as overlap
    block_index: int = 0
    joiner: str = ""  # text to put *before* this unit when joined after another unit


@dataclass
class ChunkingConfig:
    strategy: str = "structure"
    max_tokens: int = 400
    overlap_tokens: int = 60
    # Needed only for ``semantic``: maps sentences to vectors.
    embed_fn: Callable[[list[str]], list[list[float]]] | None = field(default=None, repr=False)


# ----------------------------------------------------------- span splitting
def _split_by(pattern: re.Pattern, text: str) -> list[str]:
    """Split keeping separators attached to the left piece, so pieces tile ``text``."""
    pieces, last = [], 0
    for m in pattern.finditer(text):
        if m.end() > last and m.end() < len(text):
            pieces.append(text[last : m.end()])
            last = m.end()
    pieces.append(text[last:])
    return [p for p in pieces if p]


def _token_windows(text: str, max_tokens: int) -> list[str]:
    """Last resort: cut on token boundaries (never inside a character)."""
    offsets = token_offsets(text)
    out = []
    for i in range(0, len(offsets), max_tokens):
        window = offsets[i : i + max_tokens]
        start = window[0][0] if i else 0
        end = offsets[i + max_tokens][0] if i + max_tokens < len(offsets) else len(text)
        out.append(text[start:end])
    return [p for p in out if p]


def split_text(text: str, max_tokens: int) -> list[str]:
    """Recursively split ``text`` into pieces of ≤ ``max_tokens`` that concatenate
    back to exactly ``text``: paragraphs -> lines -> sentences -> clauses -> words -> tokens."""
    if count_tokens(text) <= max_tokens:
        return [text]
    for splitter in (
        lambda t: _split_by(re.compile(r"(?<=\n\n)"), t),
        lambda t: _split_by(re.compile(r"(?<=\n)"), t),
        lambda t: _split_by(_SENTENCE_END, t),
        lambda t: _split_by(_CLAUSE_END, t),
        lambda t: _split_by(_WORD, t),
    ):
        parts = splitter(text)
        if len(parts) > 1:
            out: list[str] = []
            for p in parts:
                out.extend(split_text(p, max_tokens))
            return out
    return _token_windows(text, max_tokens)


# ------------------------------------------------------------- unit builders
def _table_units(block: Block, idx: int, max_tokens: int) -> list[_Unit]:
    """A table that fits is one atomic unit; a bigger one is split into row
    groups, each repeating the header row so every piece is self-describing."""
    tokens = count_tokens(block.text)
    if tokens <= max_tokens or not block.rows or len(block.rows) < 3:
        if tokens <= max_tokens:
            return [_Unit(block.text, tokens, block, atomic=True, block_index=idx, joiner="\n\n")]
        return [
            _Unit(p, count_tokens(p), block, atomic=True, block_index=idx, joiner="\n")
            for p in split_text(block.text, max_tokens)
        ]
    header, rows = block.rows[0], block.rows[1:]
    header_tokens = count_tokens(table_to_markdown([header]))
    budget = max(max_tokens - header_tokens, max_tokens // 4)
    units, group, group_tokens = [], [], 0
    for row in rows:
        row_tokens = count_tokens("| " + " | ".join(row) + " |") + 1  # +1 for the newline
        if group and group_tokens + row_tokens > budget:
            text = table_to_markdown([header, *group])
            units.append(_Unit(text, count_tokens(text), block, atomic=True, block_index=idx, joiner="\n\n"))
            group, group_tokens = [], 0
        group.append(row)
        group_tokens += row_tokens
    if group:
        text = table_to_markdown([header, *group])
        units.append(_Unit(text, count_tokens(text), block, atomic=True, block_index=idx, joiner="\n\n"))
    return units


def _text_units(block: Block, idx: int, max_tokens: int) -> list[_Unit]:
    text = block.text if block.type != "heading" else f"{'#' * (block.level or 1)} {block.text}"
    pieces = split_text(text, max_tokens)
    return [
        _Unit(p, count_tokens(p), block, block_index=idx, joiner="\n\n" if i == 0 else "")
        for i, p in enumerate(pieces)
    ]


def _block_units(blocks: list[Block], max_tokens: int, respect_tables: bool) -> list[_Unit]:
    units: list[_Unit] = []
    for idx, block in enumerate(blocks):
        if block.type == "table" and respect_tables:
            units.extend(_table_units(block, idx, max_tokens))
        else:
            units.extend(_text_units(block, idx, max_tokens))
    return units


MAX_SECTION_LABELS = 4  # a chunk spanning more sections lists the first few and "+N more"


def merged_section_path(paths: list[list[str]]) -> list[str]:
    """Section path for a chunk built from blocks of one or more sections.

    A chunk that merges several small sections must name *all* of them, or a
    citation points at the wrong heading (e.g. the "VPN Error Codes" text
    labelled "Incident Reporting"). Result: the common ancestor path, then one
    element listing the distinct sub-sections in document order, e.g.
    ``["IT Security Standard", "Incident Reporting; VPN Error Codes"]``.
    A path that is an ancestor of another path in the chunk (a document title
    above its first section) adds nothing and is dropped.
    """
    distinct: list[list[str]] = []
    for p in paths:
        if p and list(p) not in distinct:
            distinct.append(list(p))
    if len(distinct) <= 1:
        return distinct[0] if distinct else []
    leaves = [p for p in distinct if not any(len(o) > len(p) and o[: len(p)] == p for o in distinct)]
    if len(leaves) == 1:
        return leaves[0]
    common: list[str] = []
    for parts in zip(*leaves, strict=False):
        if any(x != parts[0] for x in parts):
            break
        common.append(parts[0])
    labels = [" > ".join(p[len(common) :]) for p in leaves]
    if len(labels) > MAX_SECTION_LABELS:
        labels = labels[:MAX_SECTION_LABELS] + [f"+{len(labels) - MAX_SECTION_LABELS} more"]
    return [*common, "; ".join(labels)]


# ------------------------------------------------------------------ packing
def _join(units: list[_Unit]) -> str:
    out = ""
    for i, u in enumerate(units):
        out += (u.joiner if i else "") + u.text
    return out.strip()


def _make_chunk(units: list[_Unit], strategy: str) -> Chunk:
    pages = [u.block.page for u in units if u.block.page is not None]
    types = list(dict.fromkeys(u.block.type for u in units))
    content = _join(units)
    return Chunk(
        ordinal=0,
        content=content,
        token_count=count_tokens(content),
        section_path=merged_section_path([u.block.section_path for u in units]),
        page_start=min(pages) if pages else None,
        page_end=max(pages) if pages else None,
        block_types=types,
        language=detect_language(content),
        strategy=strategy,
    )


def _pack(units: list[_Unit], max_tokens: int, overlap_tokens: int, strategy: str) -> list[Chunk]:
    """Greedy packing with sentence-aligned overlap carried from the previous chunk."""
    chunks: list[Chunk] = []
    current: list[_Unit] = []
    current_tokens = 0
    for unit in units:
        # A heading is never emitted alone: it travels with the content below it.
        only_headings = all(u.block.type == "heading" for u in current)
        if current and not only_headings and current_tokens + unit.tokens > max_tokens:
            chunks.append(_make_chunk(current, strategy))
            # Overlap: trailing non-atomic units of the previous chunk, up to overlap_tokens.
            tail: list[_Unit] = []
            tail_tokens = 0
            for prev in reversed(current):
                if prev.atomic or tail_tokens + prev.tokens > overlap_tokens:
                    break
                tail.insert(0, prev)
                tail_tokens += prev.tokens
            if tail_tokens + unit.tokens > max_tokens:
                tail, tail_tokens = [], 0
            current, current_tokens = list(tail), tail_tokens
        current.append(unit)
        current_tokens += unit.tokens
    if current:
        chunks.append(_make_chunk(current, strategy))
    return chunks


# --------------------------------------------------------------- strategies
def _sections(blocks: list[Block]) -> list[list[Block]]:
    """Group consecutive blocks that share a section path; a heading starts a group."""
    groups: list[list[Block]] = []
    for b in blocks:
        if not groups or b.type == "heading" or b.section_path != groups[-1][-1].section_path:
            groups.append([b])
        else:
            groups[-1].append(b)
    return groups


def _structure(doc: ExtractedDocument, cfg: ChunkingConfig) -> list[Chunk]:
    chunks: list[Chunk] = []
    pending: list[_Unit] = []  # tiny sections waiting to merge forward
    for group in _sections(doc.blocks):
        units = _block_units(group, cfg.max_tokens, respect_tables=True)
        if pending:
            same_top = pending[0].block.section_path[:1] == group[0].section_path[:1]
            if same_top and sum(u.tokens for u in pending) + sum(u.tokens for u in units) <= cfg.max_tokens:
                units = pending + units
            else:
                chunks.extend(_pack(pending, cfg.max_tokens, cfg.overlap_tokens, "structure"))
            pending = []
        if sum(u.tokens for u in units) < MIN_CHUNK_TOKENS:
            pending = units
            continue
        chunks.extend(_pack(units, cfg.max_tokens, cfg.overlap_tokens, "structure"))
    if pending:
        chunks.extend(_pack(pending, cfg.max_tokens, cfg.overlap_tokens, "structure"))
    return chunks


def _recursive(doc: ExtractedDocument, cfg: ChunkingConfig) -> list[Chunk]:
    units = _block_units(doc.blocks, cfg.max_tokens, respect_tables=False)
    return _pack(units, cfg.max_tokens, cfg.overlap_tokens, "recursive")


def _fixed(doc: ExtractedDocument, cfg: ChunkingConfig) -> list[Chunk]:
    """Token windows over the whole document text; block metadata mapped by char span."""
    parts, spans, cursor = [], [], 0
    for b in doc.blocks:
        if parts:
            cursor += 2
        spans.append((cursor, cursor + len(b.text), b))
        parts.append(b.text)
        cursor += len(b.text)
    text = "\n\n".join(parts)
    offsets = token_offsets(text)
    stride = max(1, cfg.max_tokens - cfg.overlap_tokens)
    chunks: list[Chunk] = []
    for i in range(0, len(offsets), stride):
        window = offsets[i : i + cfg.max_tokens]
        start = window[0][0] if i else 0
        end = offsets[i + cfg.max_tokens][0] if i + cfg.max_tokens < len(offsets) else len(text)
        content = text[start:end].strip()
        blocks = [b for s, e, b in spans if s < end and e > start] or [spans[-1][2]]
        pages = [b.page for b in blocks if b.page is not None]
        chunks.append(
            Chunk(
                0,
                content,
                count_tokens(content),
                merged_section_path([b.section_path for b in blocks]),
                min(pages) if pages else None,
                max(pages) if pages else None,
                list(dict.fromkeys(b.type for b in blocks)),
                detect_language(content),
                "fixed",
            )
        )
        if i + cfg.max_tokens >= len(offsets):
            break
    return chunks


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _semantic(doc: ExtractedDocument, cfg: ChunkingConfig) -> list[Chunk]:
    """Break where adjacent-sentence similarity falls in the lowest quartile."""
    if cfg.embed_fn is None:
        raise ValueError("semantic chunking needs an embedding function")
    chunks: list[Chunk] = []
    for group in _sections(doc.blocks):
        units: list[_Unit] = []
        for idx, b in enumerate(group):
            if b.type == "table":
                units.extend(_table_units(b, idx, cfg.max_tokens))
                continue
            for i, s in enumerate(_split_by(_SENTENCE_END, _text_units(b, idx, 10**9)[0].text)):
                for piece in split_text(s, cfg.max_tokens):
                    units.append(
                        _Unit(piece, count_tokens(piece), b, block_index=idx, joiner="\n\n" if i == 0 else "")
                    )
        if len(units) <= 2:
            chunks.extend(_pack(units, cfg.max_tokens, 0, "semantic"))
            continue
        vectors = cfg.embed_fn([u.text for u in units])
        sims = [_cosine(vectors[i], vectors[i + 1]) for i in range(len(units) - 1)]
        cutoff = sorted(sims)[max(0, len(sims) // 4 - 1)]
        current: list[_Unit] = [units[0]]
        for i, unit in enumerate(units[1:]):
            too_big = sum(u.tokens for u in current) + unit.tokens > cfg.max_tokens
            if too_big or (sims[i] <= cutoff and sum(u.tokens for u in current) >= MIN_CHUNK_TOKENS):
                chunks.append(_make_chunk(current, "semantic"))
                current = []
            current.append(unit)
        chunks.append(_make_chunk(current, "semantic"))
    return chunks


def chunk_document(doc: ExtractedDocument, cfg: ChunkingConfig) -> list[Chunk]:
    """Chunk an extracted document with the configured strategy.

    Returns chunks with consecutive ``ordinal`` values starting at 0.
    Deterministic for the same input and config (required for stable chunk IDs).
    Pure CPU work - no I/O (except ``semantic``, whose ``embed_fn`` may call a model).
    """
    if cfg.strategy not in STRATEGIES:
        raise ValueError(f"Unknown chunking strategy {cfg.strategy!r}")
    fn = {"structure": _structure, "recursive": _recursive, "fixed": _fixed, "semantic": _semantic}[
        cfg.strategy
    ]
    chunks = [c for c in fn(doc, cfg) if c.content.strip()]
    for i, c in enumerate(chunks):
        c.ordinal = i
    return chunks


def coverage_ratio(doc: ExtractedDocument, chunks: list[Chunk]) -> float:
    """Fraction of extracted characters (ignoring whitespace and table pipes)
    that appear in the chunks. 1.0 means nothing was lost.

    Each block's fingerprint is searched in the concatenated chunk fingerprints;
    blocks split across chunks (e.g. tables with repeated headers) are checked
    in 40-character pieces.
    """
    haystack = "".join(text_fingerprint(c.content.replace("---", "")) for c in chunks)
    total = covered = 0
    for b in doc.blocks:
        fp = text_fingerprint(b.text.replace("---", ""))
        total += len(fp)
        if fp in haystack:
            covered += len(fp)
            continue
        covered += _covered_chars(fp, haystack)
    return round(covered / total, 4) if total else 1.0


def _covered_chars(fp: str, haystack: str) -> int:
    """Greedy scan: repeatedly take the longest prefix of the remainder that
    occurs in ``haystack`` (binary search on length). Unmatched characters are
    skipped one at a time and count as lost."""
    pos = covered = 0
    while pos < len(fp):
        lo, hi = 0, len(fp) - pos
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if fp[pos : pos + mid] in haystack:
                lo = mid
            else:
                hi = mid - 1
        if lo == 0:
            pos += 1
        else:
            covered += lo
            pos += lo
    return covered
