"""Embedding providers.

``OllamaEmbedder`` (production/local) calls Ollama's ``/api/embed`` with a
*batch* of texts per request - one HTTP round trip for 16 chunks instead of
16 - and reads ``prompt_eval_count`` for exact token usage.

Model: **Qwen3-Embedding-0.6B** (``qwen3-embedding:0.6b``)
  * 1024-dimensional vectors, 32k-token context, 100+ languages, strong
    cross-lingual retrieval (a Hindi question can match an English passage).
  * Instruction-aware on the query side: queries are prefixed with
    ``Instruct: <task>\\nQuery: <question>``; documents are embedded as-is.
    Using the instruction typically improves retrieval by a few percent.

``HashEmbedder`` exists **only for automated tests** (deterministic, offline,
no model). Settings refuse it outside ``APP_ENV=test``.

Every vector is checked against ``EMBEDDING_DIMENSIONS``; a mismatch (wrong
model configured) raises instead of silently corrupting the index.
"""

import asyncio
import hashlib
import json
import math
import re
import time
from dataclasses import dataclass

import httpx

from app.core.config import settings
from app.core.metrics import embedding_latency, embedding_texts, tokens_used
from app.core.retry import TokenUsage, retry_async


class EmbeddingDimensionError(Exception):
    """The provider returned vectors of an unexpected size."""


@dataclass
class EmbeddingResult:
    vectors: list[list[float]]
    usage: TokenUsage


def query_text(question: str) -> str:
    """Qwen3-Embedding query format (instruction + query)."""
    return f"Instruct: {settings.EMBEDDING_QUERY_INSTRUCTION}\nQuery: {question}"


def _l2_normalize(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n else v


class OllamaEmbedder:
    """Batched, retried, concurrency-limited embeddings through Ollama."""

    provider = "ollama"

    def __init__(self, http: httpx.AsyncClient, model: str | None = None, dimensions: int | None = None):
        self.http = http
        self.model = model or settings.EMBEDDING_MODEL
        self.dimensions = dimensions or settings.EMBEDDING_DIMENSIONS
        # Bound concurrent embedding calls per process; Ollama queues the rest anyway,
        # but this stops one worker from opening dozens of slow requests.
        self._sem = asyncio.Semaphore(settings.EMBEDDING_MAX_CONCURRENCY)

    async def _call(self, texts: list[str]) -> tuple[list[list[float]], int]:
        async def once():
            r = await self.http.post(
                f"{settings.OLLAMA_BASE_URL}/api/embed",
                json={
                    "model": self.model,
                    "input": texts,
                    "truncate": True,
                    "keep_alive": settings.OLLAMA_KEEP_ALIVE,
                },
                timeout=httpx.Timeout(settings.EMBEDDING_TIMEOUT_SECONDS, connect=5.0),
            )
            r.raise_for_status()
            return r.json()

        async with self._sem:
            data = await retry_async(once, op="embed")
        vectors = data.get("embeddings") or []
        if len(vectors) != len(texts):
            raise EmbeddingDimensionError(f"Expected {len(texts)} vectors, got {len(vectors)}")
        for v in vectors:
            if len(v) != self.dimensions:
                raise EmbeddingDimensionError(
                    f"Model {self.model} returned {len(v)}-dim vectors; EMBEDDING_DIMENSIONS={self.dimensions}"
                )
        return [_l2_normalize(v) for v in vectors], int(data.get("prompt_eval_count") or 0)

    async def embed(self, texts: list[str], *, operation: str = "embed_document") -> EmbeddingResult:
        """Embed ``texts`` in batches of ``EMBEDDING_BATCH_SIZE``.

        Returns vectors in input order plus summed token usage. Idempotent and
        safe to retry (no side effects besides the provider call).
        """
        start = time.perf_counter()
        vectors: list[list[float]] = []
        tokens = 0
        size = settings.EMBEDDING_BATCH_SIZE
        for i in range(0, len(texts), size):
            batch_vectors, batch_tokens = await self._call(texts[i : i + size])
            vectors.extend(batch_vectors)
            tokens += batch_tokens
        elapsed = int((time.perf_counter() - start) * 1000)
        embedding_latency.record(elapsed, {"operation": operation})
        embedding_texts.add(len(texts), {"operation": operation})
        tokens_used.add(tokens, {"operation": operation, "provider": self.provider, "direction": "input"})
        return EmbeddingResult(vectors, TokenUsage(self.provider, self.model, tokens, 0, elapsed))

    async def embed_query(self, question: str, redis=None) -> EmbeddingResult:
        """Embed a search query, with a Redis cache keyed by model + text hash.

        Caching query vectors is safe: the cache key is a hash of the question
        only, and the value reveals nothing about any tenant's documents.
        A cache hit costs 0 tokens.
        """
        text = query_text(question)
        key = f"emb:q:{hashlib.sha256(f'{self.model}|{text}'.encode()).hexdigest()}"
        if redis is not None:
            try:
                cached = await redis.get(key)
                if cached:
                    return EmbeddingResult(
                        [json.loads(cached)], TokenUsage(self.provider, self.model, 0, 0, 0)
                    )
            except Exception:  # noqa: S110  # nosec B110 - cache is optional
                pass
        result = await self.embed([text], operation="embed_query")
        if redis is not None:
            try:
                await redis.set(key, json.dumps(result.vectors[0]), ex=3600)
            except Exception:  # noqa: S110  # nosec B110
                pass
        return result


class HashEmbedder:
    """TEST-ONLY deterministic embedder: hashed bag-of-words, L2-normalized.

    Shares words -> similar vectors, so retrieval tests are meaningful without a
    model. Never used outside ``APP_ENV=test`` (enforced in settings).
    """

    provider = "hash"

    def __init__(self, dimensions: int | None = None):
        self.model = "hash-bow-test"
        self.dimensions = dimensions or settings.EMBEDDING_DIMENSIONS

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dimensions
        for tok in re.findall(r"\w+", text.lower()):
            h = int(hashlib.md5(tok.encode(), usedforsecurity=False).hexdigest(), 16)
            v[h % self.dimensions] += 1.0
        return _l2_normalize(v) if any(v) else [1.0 / math.sqrt(self.dimensions)] * self.dimensions

    async def embed(self, texts: list[str], *, operation: str = "embed_document") -> EmbeddingResult:
        tokens = sum(len(t.split()) for t in texts)
        return EmbeddingResult(
            [self._vec(t) for t in texts], TokenUsage(self.provider, self.model, tokens, 0, 0)
        )

    async def embed_query(self, question: str, redis=None) -> EmbeddingResult:
        return await self.embed([question], operation="embed_query")


def build_embedder(http: httpx.AsyncClient):
    """Factory used by the API lifespan and by workers."""
    if settings.EMBEDDING_PROVIDER == "hash":
        return HashEmbedder()
    return OllamaEmbedder(http)
