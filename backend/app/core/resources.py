"""Long-lived clients shared by a whole process.

Created once (API lifespan, or once per Celery task run) and passed around,
so every request reuses pooled connections instead of opening new ones:

* ``redis``   - async Redis connection pool
* ``http``    - one ``httpx.AsyncClient`` (keep-alive pool) for Ollama, Groq,
  the reranker - opening a TCP/TLS connection per model call would add tens
  of milliseconds each time
* ``qdrant``  - async Qdrant client
* ``storage`` - S3 client (thread-safe boto3)
"""

import logging
from dataclasses import dataclass

import httpx
from qdrant_client import AsyncQdrantClient
from redis.asyncio import Redis

from app.core.redis import create_redis_client
from app.integrations.storage import ObjectStorage
from app.llm.router import LLMRouter
from app.rag.embeddings import build_embedder
from app.rag.reranker import build_reranker
from app.rag.retrieval import Retriever
from app.rag.vector_store import VectorStore, build_qdrant_client

logger = logging.getLogger(__name__)


@dataclass
class Resources:
    redis: Redis
    http: httpx.AsyncClient
    qdrant: AsyncQdrantClient
    store: VectorStore
    storage: ObjectStorage
    embedder: object
    reranker: object | None
    llm: LLMRouter
    retriever: Retriever


def build_resources(redis: Redis | None = None) -> Resources:
    """Create every client. No network I/O happens here (connections are lazy)."""
    redis = redis or create_redis_client()
    http = httpx.AsyncClient(
        limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
        timeout=httpx.Timeout(30.0, connect=5.0),
    )
    qdrant = build_qdrant_client()
    store = VectorStore(qdrant)
    embedder = build_embedder(http)
    reranker = build_reranker(http)
    return Resources(
        redis=redis,
        http=http,
        qdrant=qdrant,
        store=store,
        storage=ObjectStorage(),
        embedder=embedder,
        reranker=reranker,
        llm=LLMRouter(http),
        retriever=Retriever(store, embedder, reranker, redis),
    )


async def close_resources(res: Resources, close_redis: bool = True) -> None:
    """Close pools in reverse order of importance; never raises."""
    for name, closer in (
        ("http", res.http.aclose),
        ("qdrant", res.qdrant.close),
        ("redis", res.redis.aclose if close_redis else None),
    ):
        if closer is None:
            continue
        try:
            await closer()
        except Exception as exc:  # pragma: no cover - shutdown best effort
            logger.warning("Error closing %s: %s", name, type(exc).__name__)
