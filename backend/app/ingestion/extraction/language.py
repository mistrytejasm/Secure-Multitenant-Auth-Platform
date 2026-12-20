"""Language and script detection for multilingual documents.

We detect language per block (weighted by length) so a document that is 70%
English and 30% Hindi is recorded as ``{"en": 0.7, "hi": 0.3}`` rather than
mislabelled. The dominant language is stored on the document and each chunk
gets its own label; both are filterable in Qdrant.

``langdetect`` is seeded so results are deterministic (it is randomized by
default, which would make chunk metadata change between re-runs).

Script detection (Latin, Devanagari, Han, Arabic, ...) is used by the BM25
tokenizer: scripts written without spaces (Han, Hiragana/Katakana, Thai, ...)
need character n-grams instead of whitespace tokenization.
"""

import threading
import unicodedata
from collections import Counter

from langdetect import DetectorFactory, LangDetectException, detect_langs

DetectorFactory.seed = 0
# langdetect keeps shared mutable state: concurrent calls from several threads
# (Celery threads pool, FastAPI's thread pool) return wrong languages - measured
# 399 of 400 concurrent detections wrong (Chinese -> none, English -> "af").
# Detection takes ~1 ms, so serializing it is cheap.
_DETECT_LOCK = threading.Lock()

MIN_CHARS_FOR_DETECTION = 12


def detect_language(text: str) -> str | None:
    """Best-guess ISO 639-1 code (``en``, ``hi``, ``zh-cn`` ...) or ``None`` if too short."""
    sample = text.strip()[:2000]
    if len(sample) < MIN_CHARS_FOR_DETECTION:
        return None
    try:
        with _DETECT_LOCK:
            langs = detect_langs(sample)
    except LangDetectException:
        return None
    return langs[0].lang if langs else None


def language_distribution(texts: list[str]) -> dict[str, float]:
    """Share of characters per detected language across ``texts`` (sums to ~1)."""
    weights: Counter[str] = Counter()
    for t in texts:
        lang = detect_language(t)
        if lang:
            weights[lang] += len(t)
    total = sum(weights.values())
    if not total:
        return {}
    return {k: round(v / total, 3) for k, v in weights.most_common(8)}


def char_script(ch: str) -> str:
    """Coarse script of one character from its Unicode name (no extra dependency)."""
    if ch.isascii():
        return "LATIN" if ch.isalpha() else "COMMON"
    try:
        name = unicodedata.name(ch)
    except ValueError:
        return "UNKNOWN"
    for script in (
        "CJK",
        "HIRAGANA",
        "KATAKANA",
        "HANGUL",
        "THAI",
        "LAO",
        "KHMER",
        "MYANMAR",
        "DEVANAGARI",
        "GUJARATI",
        "BENGALI",
        "GURMUKHI",
        "TAMIL",
        "TELUGU",
        "KANNADA",
        "MALAYALAM",
        "ARABIC",
        "HEBREW",
        "CYRILLIC",
        "GREEK",
        "LATIN",
    ):
        if name.startswith(script):
            return script
    return "OTHER"


# Scripts that do not use spaces between words.
NO_SPACE_SCRIPTS = frozenset({"CJK", "HIRAGANA", "KATAKANA", "THAI", "LAO", "KHMER", "MYANMAR"})
