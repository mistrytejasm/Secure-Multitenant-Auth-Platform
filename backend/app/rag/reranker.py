"""Cross-encoder reranking with Qwen3-Reranker-0.6B.

Bi-encoder (embeddings) vs cross-encoder (reranker)
---------------------------------------------------
* The **embedding model** encodes the question and each passage *separately*
  into vectors; similarity is a dot product. Fast (passages are pre-computed),
  but the model never sees question and passage together.
* A **cross-encoder** reads ``(question, passage)`` *together* and outputs a
  relevance probability. Much more accurate (it can check that the passage
  actually answers the question), but it must run once per pair at query
  time - so we only rerank the top ``RERANK_CANDIDATES`` fused results.

Qwen3-Reranker scores ``P("yes")`` for "does this passage answer the query?".
It is served by llama.cpp (``llama-server --reranking``) because Ollama has no
rerank API; the official ``ggml-org`` GGUF conversion keeps the scoring head.

Scores are probabilities in ``[0, 1]``. Usage tokens are returned by the server
and recorded as ``operation=rerank``.
"""

import asyncio
import time
from dataclasses import dataclass

import httpx

from app.core.config import settings
from app.core.metrics import tokens_used
from app.core.retry import TokenUsage, retry_async


@dataclass
class RerankResult:
    scores: list[float]  # same order as the input passages
    usage: TokenUsage


class LlamaCppReranker:
    """Client for llama.cpp's ``/v1/rerank`` endpoint."""

    provider = "llamacpp"

    def __init__(self, http: httpx.AsyncClient):
        self.http = http
        self.model = settings.RERANKER_MODEL
        self._sem = asyncio.Semaphore(settings.RERANKER_MAX_CONCURRENCY)

    async def rerank(self, query: str, passages: list[str]) -> RerankResult:
        """Score every passage against ``query``. Retries transient failures."""
        if not passages:
            return RerankResult([], TokenUsage(self.provider, self.model))
        start = time.perf_counter()

        async def once():
            r = await self.http.post(
                f"{settings.RERANKER_URL}/v1/rerank",
                json={"model": self.model, "query": query, "documents": passages, "top_n": len(passages)},
                timeout=httpx.Timeout(settings.RERANKER_TIMEOUT_SECONDS, connect=3.0),
            )
            r.raise_for_status()
            return r.json()

        async with self._sem:
            data = await retry_async(once, attempts=3, op="rerank")
        scores = [0.0] * len(passages)
        for item in data.get("results", []):
            scores[item["index"]] = float(item["relevance_score"])
        tokens = int((data.get("usage") or {}).get("prompt_tokens") or 0)
        tokens_used.add(tokens, {"operation": "rerank", "provider": self.provider, "direction": "input"})
        return RerankResult(
            scores,
            TokenUsage(self.provider, self.model, tokens, 0, int((time.perf_counter() - start) * 1000)),
        )

    async def ping(self) -> bool:
        r = await self.http.get(f"{settings.RERANKER_URL}/health", timeout=3.0)
        return r.status_code == 200


def build_reranker(http: httpx.AsyncClient) -> LlamaCppReranker | None:
    """``None`` when reranking is disabled (retrieval then uses fused order)."""
    if settings.RERANKER_PROVIDER == "none":
        return None
    return LlamaCppReranker(http)
