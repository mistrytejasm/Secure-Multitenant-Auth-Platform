"""Hybrid retrieval pipeline.

Stages (each timed and exported as ``rag.retrieval.stage.latency``)::

    normalize -> [rewrite] -> decompose -> embed + BM25-encode
      -> dense search  ┐ (concurrently, both tenant+KB filtered inside Qdrant)
      -> sparse search ┘
      -> Reciprocal Rank Fusion
      -> authorize against PostgreSQL (tenant, KB, live doc, current version)
      -> de-duplicate
      -> cross-encoder rerank (top RERANK_CANDIDATES)
      -> select top FINAL_TOP_K within CONTEXT_TOKEN_BUDGET
      -> parent expansion (neighbouring chunk of the same section, if budget allows)

Modes (for evaluation): ``dense``, ``sparse``, ``hybrid``; ``rerank`` on/off.
"""

import asyncio
import time
import uuid
from dataclasses import dataclass, field

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.metrics import retrieval_stage_latency
from app.core.retry import TokenUsage
from app.models.rag import Document, DocumentChunk
from app.rag import sparse
from app.rag.query import decompose, normalize_query
from app.rag.vector_store import Hit, VectorStore, tenant_filter


@dataclass
class Candidate:
    """A retrieved chunk with every score the pipeline computed."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    knowledge_base_id: uuid.UUID
    document_name: str
    content: str
    section_path: str | None
    page_start: int | None
    page_end: int | None
    ordinal: int
    version: int
    token_count: int
    content_hash: str
    language: str | None
    dense_rank: int | None = None
    sparse_rank: int | None = None
    dense_score: float | None = None
    sparse_score: float | None = None
    rrf_score: float = 0.0
    rerank_score: float | None = None
    context: str = ""  # text given to the LLM (content + optional neighbour)

    @property
    def best_score(self) -> float:
        return self.rerank_score if self.rerank_score is not None else self.rrf_score

    def public(self) -> dict:
        return {
            "chunk_id": str(self.chunk_id),
            "document_id": str(self.document_id),
            "document_name": self.document_name,
            "page_start": self.page_start,
            "page_end": self.page_end,
            "section": self.section_path,
            "snippet": self.content[:400],
            "scores": {
                "dense": self.dense_score,
                "sparse": self.sparse_score,
                "rrf": round(self.rrf_score, 6),
                "rerank": self.rerank_score,
            },
        }


@dataclass
class RetrievalOptions:
    mode: str = "hybrid"  # dense | sparse | hybrid
    rerank: bool = True
    final_top_k: int | None = None
    dense_top_k: int | None = None
    sparse_top_k: int | None = None
    rerank_candidates: int | None = None
    sparse_weight: float | None = None  # RRF weight of the BM25 list (dense = 1.0)
    context_token_budget: int | None = None
    parent_expansion: bool = True
    document_ids: list[uuid.UUID] | None = None
    languages: list[str] | None = None


@dataclass
class RetrievalResult:
    query: str
    sub_queries: list[str]
    candidates: list[Candidate]
    timings_ms: dict[str, float] = field(default_factory=dict)
    usage: list[tuple[str, TokenUsage]] = field(default_factory=list)  # (operation, usage)
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def evidence_score(self) -> float:
        return max((c.best_score for c in self.candidates), default=0.0)


def reciprocal_rank_fusion(
    ranked_lists: list[list[uuid.UUID]], k: int, weights: list[float] | None = None
) -> dict[uuid.UUID, float]:
    """RRF: ``score(d) = Σ_lists w_list / (k + rank_in_list(d))`` (rank starts at 1).

    Why RRF: dense cosine scores (≈0.3-0.9) and BM25 scores (0-30+) live on
    different scales, so adding them is meaningless. RRF uses only *ranks*,
    needs no score normalisation or training, and rewards documents that
    several retrievers agree on. ``k=60`` (from the original paper) damps the
    influence of the very top ranks so one retriever can't dominate.

    Weights (default all 1.0) let one retriever count less - e.g. BM25 cannot
    match across languages, so for a multilingual corpus its list is noisier.
    """
    weights = weights or [1.0] * len(ranked_lists)
    scores: dict[uuid.UUID, float] = {}
    for ranked, w in zip(ranked_lists, weights, strict=True):
        for rank, chunk_id in enumerate(ranked, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + w / (k + rank)
    return scores


class Timer:
    def __init__(self, timings: dict, name: str):
        self.timings, self.name = timings, name

    def __enter__(self):
        self.start = time.perf_counter()
        return self

    def __exit__(self, *exc):
        ms = (time.perf_counter() - self.start) * 1000
        self.timings[self.name] = round(self.timings.get(self.name, 0) + ms, 2)
        retrieval_stage_latency.record(ms, {"stage": self.name})


class Retriever:
    """Runs the pipeline. Stateless apart from shared clients."""

    def __init__(self, store: VectorStore, embedder, reranker=None, redis=None):
        self.store = store
        self.embedder = embedder
        self.reranker = reranker
        self.redis = redis

    async def _search_one(self, q: str, flt, opts: RetrievalOptions, result: RetrievalResult):
        dense_hits: list[Hit] = []
        sparse_hits: list[Hit] = []
        tasks = []
        if opts.mode in ("dense", "hybrid"):
            with Timer(result.timings_ms, "embed_query"):
                emb = await self.embedder.embed_query(q, self.redis)
            result.usage.append(("embed_query", emb.usage))
            tasks.append(
                (
                    "dense",
                    self.store.dense_search(emb.vectors[0], flt, opts.dense_top_k or settings.DENSE_TOP_K),
                )
            )
        if opts.mode in ("sparse", "hybrid"):
            tasks.append(
                (
                    "sparse",
                    self.store.sparse_search(
                        sparse.encode_query(q), flt, opts.sparse_top_k or settings.SPARSE_TOP_K
                    ),
                )
            )
        with Timer(result.timings_ms, "vector_search"):
            outputs = await asyncio.gather(*(t for _, t in tasks))
        for (name, _), hits in zip(tasks, outputs, strict=True):
            if name == "dense":
                dense_hits = hits
            else:
                sparse_hits = hits
        return dense_hits, sparse_hits

    async def retrieve(
        self,
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        knowledge_base_ids: list[uuid.UUID],
        question: str,
        opts: RetrievalOptions | None = None,
    ) -> RetrievalResult:
        """Retrieve evidence for ``question`` inside the caller's authorized scope.

        ``tenant_id`` and ``knowledge_base_ids`` MUST come from server-side
        authorization. Read-only: performs Qdrant searches, model calls and
        SELECTs; writes nothing.
        """
        opts = opts or RetrievalOptions()
        query = normalize_query(question)
        result = RetrievalResult(query=query, sub_queries=decompose(query), candidates=[])
        if not knowledge_base_ids:
            return result
        flt = tenant_filter(
            tenant_id, knowledge_base_ids, document_ids=opts.document_ids, languages=opts.languages
        )

        # 1. dense + sparse per sub-query
        ranked_lists: list[list[uuid.UUID]] = []
        weights: list[float] = []
        sparse_w = settings.RRF_SPARSE_WEIGHT if opts.sparse_weight is None else opts.sparse_weight
        dense_info: dict[uuid.UUID, tuple[int, float]] = {}
        sparse_info: dict[uuid.UUID, tuple[int, float]] = {}
        for sq in result.sub_queries:
            dense_hits, sparse_hits = await self._search_one(sq, flt, opts, result)
            if dense_hits:
                ranked_lists.append([h.chunk_id for h in dense_hits])
                weights.append(1.0)
            if sparse_hits:
                ranked_lists.append([h.chunk_id for h in sparse_hits])
                weights.append(sparse_w if opts.mode == "hybrid" else 1.0)
            for rank, h in enumerate(dense_hits, 1):
                dense_info.setdefault(h.chunk_id, (rank, h.score))
            for rank, h in enumerate(sparse_hits, 1):
                sparse_info.setdefault(h.chunk_id, (rank, h.score))
        result.counts.update(dense=len(dense_info), sparse=len(sparse_info))

        # 2. fusion
        with Timer(result.timings_ms, "fusion"):
            fused = reciprocal_rank_fusion(ranked_lists, settings.RRF_K, weights)
        ordered_ids = sorted(fused, key=lambda cid: fused[cid], reverse=True)
        result.counts["fused"] = len(ordered_ids)

        # 3. authorize every candidate against PostgreSQL (source of truth)
        with Timer(result.timings_ms, "authorize"):
            candidates = await self._load_authorized(db, tenant_id, knowledge_base_ids, ordered_ids)
        result.counts["authorized"] = len(candidates)
        for c in candidates:
            c.rrf_score = fused[c.chunk_id]
            if c.chunk_id in dense_info:
                c.dense_rank, c.dense_score = dense_info[c.chunk_id]
            if c.chunk_id in sparse_info:
                c.sparse_rank, c.sparse_score = sparse_info[c.chunk_id]

        # 4. de-duplicate identical content (same text uploaded twice, overlaps)
        with Timer(result.timings_ms, "dedupe"):
            seen: set[str] = set()
            unique = []
            for c in sorted(candidates, key=lambda c: c.rrf_score, reverse=True):
                if c.content_hash in seen:
                    continue
                seen.add(c.content_hash)
                unique.append(c)
        candidates = unique
        result.counts["deduped"] = len(candidates)

        # 5. rerank
        if opts.rerank and self.reranker is not None and candidates:
            pool = candidates[: opts.rerank_candidates or settings.RERANK_CANDIDATES]
            passages = [self._passage(c) for c in pool]
            with Timer(result.timings_ms, "rerank"):
                rr = await self.reranker.rerank(query, passages)
            result.usage.append(("rerank", rr.usage))
            for c, s in zip(pool, rr.scores, strict=True):
                c.rerank_score = round(s, 6)
            candidates = sorted(pool, key=lambda c: c.rerank_score or 0.0, reverse=True)

        # 6. context selection within the token budget
        with Timer(result.timings_ms, "select"):
            result.candidates = self._select(candidates, opts)
        if opts.parent_expansion and result.candidates:
            with Timer(result.timings_ms, "parent_expansion"):
                await self._expand(db, tenant_id, result.candidates, opts)
        result.counts["final"] = len(result.candidates)
        return result

    @staticmethod
    def _passage(c: Candidate) -> str:
        header = f"{c.document_name}" + (f" — {c.section_path}" if c.section_path else "")
        return f"{header}\n{c.content}"

    async def _load_authorized(
        self, db: AsyncSession, tenant_id: uuid.UUID, kb_ids: list[uuid.UUID], ids: list[uuid.UUID]
    ) -> list[Candidate]:
        """Keep only chunks that belong to this tenant, an allowed KB, a live
        (not deleted) document, and the document's *indexed* (served) version.

        This closes the gap between Qdrant and PostgreSQL: a document deleted a
        second ago (Qdrant cleanup still queued) or a superseded version can
        never reach the LLM.
        """
        if not ids:
            return []
        rows = (
            await db.execute(
                select(DocumentChunk, Document.filename)
                .join(
                    Document,
                    and_(
                        Document.id == DocumentChunk.document_id,
                        Document.indexed_version == DocumentChunk.version,
                    ),
                )
                .where(
                    DocumentChunk.id.in_(ids),
                    DocumentChunk.tenant_id == tenant_id,
                    Document.tenant_id == tenant_id,
                    Document.knowledge_base_id.in_(kb_ids),
                    Document.deleted_at.is_(None),
                )
            )
        ).all()
        return [
            Candidate(
                chunk_id=ch.id,
                document_id=ch.document_id,
                knowledge_base_id=ch.knowledge_base_id,
                document_name=filename,
                content=ch.content,
                section_path=ch.section_path,
                page_start=ch.page_start,
                page_end=ch.page_end,
                ordinal=ch.ordinal,
                version=ch.version,
                token_count=ch.token_count,
                content_hash=ch.content_hash,
                language=ch.language,
                context=ch.content,
            )
            for ch, filename in rows
        ]

    @staticmethod
    def _select(candidates: list[Candidate], opts: RetrievalOptions) -> list[Candidate]:
        budget = opts.context_token_budget or settings.CONTEXT_TOKEN_BUDGET
        top_k = opts.final_top_k or settings.FINAL_TOP_K
        chosen, used = [], 0
        for c in candidates:
            if len(chosen) >= top_k:
                break
            if used + c.token_count > budget and chosen:
                continue
            chosen.append(c)
            used += c.token_count
        return chosen

    async def _expand(
        self, db: AsyncSession, tenant_id: uuid.UUID, chosen: list[Candidate], opts: RetrievalOptions
    ) -> None:
        """Parent-child expansion: small chunks are precise for *matching*, but
        the LLM benefits from surrounding text. If budget remains, append the
        next chunk of the same section (same document/version) to a candidate's
        context. Never adds chunks from other sections or documents."""
        budget = opts.context_token_budget or settings.CONTEXT_TOKEN_BUDGET
        used = sum(c.token_count for c in chosen)
        chosen_ids = {c.chunk_id for c in chosen}
        wanted = [(c.document_id, c.version, c.ordinal + 1) for c in chosen]
        if not wanted:
            return
        rows = (
            (
                await db.execute(
                    select(DocumentChunk)
                    .where(
                        DocumentChunk.tenant_id == tenant_id,
                        DocumentChunk.document_id.in_({w[0] for w in wanted}),
                    )
                    .where(DocumentChunk.ordinal.in_({w[2] for w in wanted}))
                )
            )
            .scalars()
            .all()
        )
        by_key = {(r.document_id, r.version, r.ordinal): r for r in rows}
        for c in chosen:
            nxt = by_key.get((c.document_id, c.version, c.ordinal + 1))
            if nxt is None or nxt.id in chosen_ids or nxt.section_path != c.section_path:
                continue
            if used + nxt.token_count > budget:
                continue
            c.context = f"{c.content}\n{nxt.content}"
            used += nxt.token_count
