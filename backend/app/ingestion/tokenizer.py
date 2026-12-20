"""Token counting with the *embedding model's own* tokenizer (Qwen3).

Why not count characters or words: token cost varies hugely by script. With
the Qwen3 tokenizer, 36 English characters are ~10 tokens, but 65 Hindi
characters are ~59 tokens. A character-based chunk size would make Hindi
chunks ~4x larger (in tokens) than English ones and could exceed the model's
input limit. Counting real tokens makes ``CHUNK_MAX_TOKENS`` mean the same
thing in every language.

The tokenizer file (~11 MB) is downloaded once from Hugging Face into
``TOKENIZER_CACHE_DIR`` (the Docker image bakes it in at build time).
"""

import os
from functools import lru_cache

from tokenizers import Tokenizer

from app.core.config import settings


@lru_cache(maxsize=1)
def get_tokenizer() -> Tokenizer:
    """Load (once per process) the tokenizer named by ``TOKENIZER_NAME``.

    Looks for ``<cache>/<name>/tokenizer.json`` first so containers work offline.
    """
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    local = os.path.join(
        settings.TOKENIZER_CACHE_DIR, settings.TOKENIZER_NAME.replace("/", "__"), "tokenizer.json"
    )
    if os.path.exists(local):
        return Tokenizer.from_file(local)
    tok = Tokenizer.from_pretrained(settings.TOKENIZER_NAME)
    os.makedirs(os.path.dirname(local), exist_ok=True)
    tok.save(local)
    return tok


def count_tokens(text: str) -> int:
    """Number of model tokens in ``text`` (no special tokens)."""
    if not text:
        return 0
    return len(get_tokenizer().encode(text, add_special_tokens=False).ids)


def token_offsets(text: str) -> list[tuple[int, int]]:
    """Character ``(start, end)`` span of every token - lets us cut text on token
    boundaries without ever splitting inside a multi-byte character."""
    if not text:
        return []
    return get_tokenizer().encode(text, add_special_tokens=False).offsets
