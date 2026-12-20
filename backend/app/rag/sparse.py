"""Multilingual BM25 sparse vectors for Qdrant.

What BM25 does: scores a passage by how many of the query's *exact terms* it
contains, rewarding rare terms (IDF) and saturating repeated ones (k1),
normalised for passage length (b). Dense embeddings capture meaning; BM25
catches exact identifiers - error codes, product names, "Section 4.2.1",
people's names - that embeddings often blur.

How it's split between us and Qdrant:
* We compute the **term-frequency part** per chunk::

      tf * (k1 + 1) / (tf + k1 * (1 - b + b * doc_len / avg_len))

* Qdrant multiplies by **IDF** at query time (``Modifier.IDF``), computed
  from the collection, so IDF stays correct as documents are added/removed.

Multilingual tokenization (no English-only assumptions):
* Unicode NFC + ``casefold`` (handles German ß, Greek final sigma, ...).
* Words = runs of letters/digits/combining marks (``\\w`` is Unicode-aware,
  so Devanagari, Arabic, Cyrillic words stay whole; matras are kept).
* Scripts written without spaces (Chinese, Japanese, Thai, ...) are split
  into overlapping **character bigrams** (plus the single character), the
  standard approach when no language-specific segmenter is available.
* No stemming or stopword list: both are language specific; IDF already
  down-weights very common words in every language.

Terms are hashed to 32-bit indices (Qdrant sparse indices are uint32).
Collisions are possible but rare (~4 billion buckets) and only add noise.
"""

import hashlib
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

from app.ingestion.extraction.language import NO_SPACE_SCRIPTS, char_script

K1 = 1.2
B = 0.75
AVG_LEN = 256.0  # typical chunk length in terms; used for length normalisation

_WORD = re.compile(r"[\wऀ-෿฀-๿‌‍]+", re.UNICODE)


@dataclass
class SparseVector:
    indices: list[int]
    values: list[float]


def _term_id(term: str) -> int:
    return int.from_bytes(hashlib.blake2b(term.encode("utf-8"), digest_size=4).digest(), "big")


def _split_no_space(word: str) -> list[str]:
    """Split runs of no-space scripts into char bigrams; keep other runs whole."""
    terms: list[str] = []
    run, run_is_cjk = "", None
    for ch in word:
        cjk = char_script(ch) in NO_SPACE_SCRIPTS
        if run and cjk != run_is_cjk:
            terms.extend(_emit(run, run_is_cjk))
            run = ""
        run += ch
        run_is_cjk = cjk
    if run:
        terms.extend(_emit(run, run_is_cjk))
    return terms


def _emit(run: str, cjk: bool | None) -> list[str]:
    if not cjk:
        return [run]
    if len(run) == 1:
        return [run]
    return [run[i : i + 2] for i in range(len(run) - 1)]


def tokenize(text: str) -> list[str]:
    """Language-agnostic term list for BM25."""
    t = unicodedata.normalize("NFC", text).casefold()
    terms: list[str] = []
    for word in _WORD.findall(t):
        word = word.strip("_")
        if word:
            terms.extend(_split_no_space(word))
    return terms


def encode_document(text: str) -> SparseVector:
    """BM25 term-frequency weights for one chunk (IDF applied by Qdrant)."""
    terms = tokenize(text)
    if not terms:
        return SparseVector([], [])
    tf = Counter(terms)
    norm = K1 * (1 - B + B * len(terms) / AVG_LEN)
    weights: dict[int, float] = {}
    for term, f in tf.items():
        idx = _term_id(term)
        weights[idx] = weights.get(idx, 0.0) + f * (K1 + 1) / (f + norm)
    items = sorted(weights.items())
    return SparseVector([i for i, _ in items], [round(w, 5) for _, w in items])


def encode_query(text: str) -> SparseVector:
    """Query side: each distinct term weight 1.0 (score = Σ IDF * doc weight)."""
    ids = sorted({_term_id(t) for t in tokenize(text)})
    return SparseVector(ids, [1.0] * len(ids))
