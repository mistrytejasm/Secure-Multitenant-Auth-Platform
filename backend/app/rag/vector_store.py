"""Qdrant vector store: collection design, idempotent upserts, filtered search.

Collection design
-----------------
**One collection per embedding model+dimension** (e.g.
``rag_chunks_qwen3_embedding_0_6b_1024``), shared by all tenants, with the
tenant as a *payload partition*:

* ``tenant_id`` has a keyword index with ``is_tenant=true``. Qdrant then
  stores each tenant's points together on disk and builds per-tenant HNSW
  graphs (``payload_m``), so a filtered search only walks that tenant's graph.
* The global HNSW graph is disabled (``m=0``): every search in this system is
  tenant-filtered, so a cross-tenant graph would be wasted memory.

Why not one collection per tenant? Thousands of collections each carry fixed
overhead (segments, WAL, optimizer threads) and make schema changes painful.
Payload partitioning is Qdrant's recommended multitenancy model for many
small-to-medium tenants. A very large tenant can still be moved to a
dedicated collection later ("tiered multitenancy") without changing the API.

Why per model: vectors from different models are not comparable. A model
change creates a new collection; documents are re-indexed into it (new
``document_versions`` row) and the old collection is dropped afterwards.

Each point has two named vectors: ``dense`` (cosine) and ``sparse`` (BM25,
IDF modifier). Point ID = chunk ID (deterministic), so an upsert of the same
chunk overwrites rather than duplicates - this is what makes indexing
idempotent under at-least-once delivery.

Security: every search goes through :func:`tenant_filter`, which **requires**
a tenant ID and a non-empty list of allowed knowledge-base IDs; there is no
code path that searches without them.
"""

import re
import uuid
from dataclasses import dataclass

from qdrant_client import AsyncQdrantClient, models

from app.core.config import settings
from app.rag.sparse import SparseVector

DENSE = "dense"
SPARSE = "sparse"


def collection_name(model: str | None = None, dims: int | None = None) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (model or settings.EMBEDDING_MODEL).lower()).strip("_")
    return f"{settings.QDRANT_COLLECTION_PREFIX}_{slug}_{dims or settings.EMBEDDING_DIMENSIONS}"


@dataclass
class PointIn:
    chunk_id: uuid.UUID
    dense: list[float]
    sparse: SparseVector
    payload: dict


@dataclass
class Hit:
    chunk_id: uuid.UUID
    score: float
    payload: dict


class TenantFilterError(ValueError):
    """Raised when a search is attempted without tenant/KB scoping."""


def tenant_filter(
    tenant_id: uuid.UUID,
    knowledge_base_ids: list[uuid.UUID],
    *,
    document_ids: list[uuid.UUID] | None = None,
    languages: list[str] | None = None,
) -> models.Filter:
    """Build the mandatory security filter (+ optional metadata filters).

    The tenant and KB IDs must come from server-side authorization
    (``kb_service.readable_kb_ids``), never from the request body.
    """
    if not tenant_id or not knowledge_base_ids:
        raise TenantFilterError("Vector search requires a tenant and at least one knowledge base.")
    must: list[models.Condition] = [
        models.FieldCondition(key="tenant_id", match=models.MatchValue(value=str(tenant_id))),
        models.FieldCondition(
            key="knowledge_base_id", match=models.MatchAny(any=[str(k) for k in knowledge_base_ids])
        ),
    ]
    if document_ids:
        must.append(
            models.FieldCondition(
                key="document_id", match=models.MatchAny(any=[str(d) for d in document_ids])
            )
        )
    if languages:
        must.append(models.FieldCondition(key="language", match=models.MatchAny(any=languages)))
    return models.Filter(must=must)


class VectorStore:
    """Async Qdrant wrapper bound to the current embedding model's collection."""

    def __init__(self, client: AsyncQdrantClient, collection: str | None = None, dims: int | None = None):
        self.client = client
        self.collection = collection or collection_name()
        self.dims = dims or settings.EMBEDDING_DIMENSIONS

    async def ensure_collection(self) -> None:
        """Create the collection and payload indexes if missing. Idempotent."""
        if not await self.client.collection_exists(self.collection):
            try:
                await self.client.create_collection(
                    self.collection,
                    vectors_config={
                        DENSE: models.VectorParams(size=self.dims, distance=models.Distance.COSINE)
                    },
                    sparse_vectors_config={SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)},
                    hnsw_config=models.HnswConfigDiff(m=0, payload_m=16),
                )
            except Exception:
                # Another process created it concurrently - fine as long as it exists now.
                if not await self.client.collection_exists(self.collection):
                    raise
        await self.client.create_payload_index(
            self.collection,
            "tenant_id",
            field_schema=models.KeywordIndexParams(type=models.KeywordIndexType.KEYWORD, is_tenant=True),
        )
        for field in ("knowledge_base_id", "document_id", "language"):
            await self.client.create_payload_index(
                self.collection, field, field_schema=models.PayloadSchemaType.KEYWORD
            )
        await self.client.create_payload_index(
            self.collection, "version", field_schema=models.PayloadSchemaType.INTEGER
        )

    async def upsert(self, points: list[PointIn], batch_size: int = 128) -> None:
        """Insert-or-replace points by chunk ID (idempotent). Waits for durability."""
        for i in range(0, len(points), batch_size):
            batch = points[i : i + batch_size]
            await self.client.upsert(
                self.collection,
                points=[
                    models.PointStruct(
                        id=str(p.chunk_id),
                        vector={
                            DENSE: p.dense,
                            SPARSE: models.SparseVector(indices=p.sparse.indices, values=p.sparse.values),
                        },
                        payload=p.payload,
                    )
                    for p in batch
                ],
                wait=True,
            )

    async def dense_search(self, vector: list[float], flt: models.Filter, limit: int) -> list[Hit]:
        res = await self.client.query_points(
            self.collection, query=vector, using=DENSE, query_filter=flt, limit=limit, with_payload=True
        )
        return [Hit(uuid.UUID(str(p.id)), float(p.score), p.payload or {}) for p in res.points]

    async def sparse_search(self, vector: SparseVector, flt: models.Filter, limit: int) -> list[Hit]:
        if not vector.indices:
            return []
        res = await self.client.query_points(
            self.collection,
            query=models.SparseVector(indices=vector.indices, values=vector.values),
            using=SPARSE,
            query_filter=flt,
            limit=limit,
            with_payload=True,
        )
        return [Hit(uuid.UUID(str(p.id)), float(p.score), p.payload or {}) for p in res.points]

    def _doc_filter(self, tenant_id: uuid.UUID, document_id: uuid.UUID) -> list[models.Condition]:
        return [
            models.FieldCondition(key="tenant_id", match=models.MatchValue(value=str(tenant_id))),
            models.FieldCondition(key="document_id", match=models.MatchValue(value=str(document_id))),
        ]

    async def delete_document(self, tenant_id: uuid.UUID, document_id: uuid.UUID) -> None:
        """Remove every point of a document (all versions). Idempotent."""
        await self.client.delete(
            self.collection,
            points_selector=models.FilterSelector(
                filter=models.Filter(must=self._doc_filter(tenant_id, document_id))
            ),
            wait=True,
        )

    async def delete_other_versions(
        self, tenant_id: uuid.UUID, document_id: uuid.UUID, keep_version: int
    ) -> None:
        """After a re-index succeeds, drop points of older versions. Idempotent."""
        await self.client.delete(
            self.collection,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=self._doc_filter(tenant_id, document_id),
                    must_not=[
                        models.FieldCondition(key="version", match=models.MatchValue(value=keep_version))
                    ],
                )
            ),
            wait=True,
        )

    async def count_document(
        self, tenant_id: uuid.UUID, document_id: uuid.UUID, version: int | None = None
    ) -> int:
        must = self._doc_filter(tenant_id, document_id)
        if version is not None:
            must.append(models.FieldCondition(key="version", match=models.MatchValue(value=version)))
        res = await self.client.count(self.collection, count_filter=models.Filter(must=must), exact=True)
        return res.count

    async def delete_version(self, tenant_id: uuid.UUID, document_id: uuid.UUID, version: int) -> None:
        """Remove one version's points (e.g. a half-indexed version that will never be served)."""
        must = self._doc_filter(tenant_id, document_id)
        must.append(models.FieldCondition(key="version", match=models.MatchValue(value=version)))
        await self.client.delete(
            self.collection, points_selector=models.FilterSelector(filter=models.Filter(must=must)), wait=True
        )

    async def scroll_page(self, offset: str | None, limit: int = 1000) -> tuple[list[dict], str | None]:
        """One page of ``{tenant_id, document_id, version}`` payloads in ID order
        (no vectors), plus the offset of the next page (``None`` at the end).
        Used by the reconciliation orphan sweep."""
        points, next_offset = await self.client.scroll(
            self.collection,
            limit=limit,
            offset=offset,
            with_payload=models.PayloadSelectorInclude(include=["tenant_id", "document_id", "version"]),
            with_vectors=False,
        )
        return [p.payload or {} for p in points], (str(next_offset) if next_offset is not None else None)


def build_qdrant_client() -> AsyncQdrantClient:
    return AsyncQdrantClient(
        url=settings.QDRANT_URL,
        api_key=settings.QDRANT_API_KEY or None,
        timeout=int(settings.QDRANT_TIMEOUT_SECONDS),
        prefer_grpc=False,
    )
