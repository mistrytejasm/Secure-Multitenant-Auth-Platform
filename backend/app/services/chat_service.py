"""Grounded question answering (chat) and search.

One async generator, :func:`run_chat`, does the whole flow and yields events;
the JSON endpoint collects them, the SSE endpoint streams them::

    meta      {conversation_id, message_id, query_id}
    status    {stage: "retrieving" | "generating"}
    sources   [{marker, document_name, pages, section, snippet, scores}]
    provider  {provider, model, fallback}
    token     {text}                       (many)
    done      {answer, citations, grounding_status, usage, latency_ms, ...}
    error     {code, message}

Flow::

    1. scope      KBs the caller may read (PostgreSQL), intersected with request
    2. quota      reserve estimated tokens (short committed transaction)
    3. persist    user message (+ conversation) committed before any model call
    4. rewrite    follow-up -> standalone question (only with history)
    5. retrieve   hybrid search + rerank (see app.rag.retrieval)
    6. abstain?   nothing retrieved -> answer "not found" WITHOUT calling the LLM
    7. generate   stream from Ollama, fall back to Groq before the first token
    8. validate   strip invalid [n], citations from DB metadata, grounding status
    9. persist    assistant message, citations, usage rows; settle the quota

Client disconnects: Starlette cancels the generator. The ``finally`` block
runs inside a *shielded* cancel scope, so the partial answer is still saved
(status ``interrupted``), usage that was really consumed is recorded, the
quota reservation is settled and the concurrency slot is released.

The generator uses its own DB sessions (not the request's ``get_db``), because
a streaming response outlives the request handler.
"""

import logging
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import anyio
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext
from app.core.config import settings
from app.core.exceptions import DomainError, NotFoundError
from app.core.metrics import abstentions, answers, llm_ttft, tracer
from app.core.resources import Resources
from app.core.retry import TokenUsage
from app.db.session import AsyncSessionLocal, set_tenant_context
from app.models.rag import Citation, Conversation, Message
from app.rag.generation import (
    NO_ANSWER,
    PROMPT_VERSION,
    build_messages,
    localize_abstention,
    not_found_text,
    validate_answer,
)
from app.rag.query import rewrite_with_history
from app.rag.retrieval import RetrievalOptions, RetrievalResult
from app.ratelimit.policies import concurrency_slot
from app.services import kb_service, quota_service, usage_service

logger = logging.getLogger(__name__)


@dataclass
class ChatRequest:
    message: str
    conversation_id: uuid.UUID | None
    knowledge_base_ids: list[uuid.UUID] | None
    document_ids: list[uuid.UUID] | None = None
    mode: str = "hybrid"
    rerank: bool = True


@dataclass
class _State:
    usages: list[tuple[str, TokenUsage]] = field(default_factory=list)
    answer: str = ""
    provider: str | None = None
    model: str | None = None
    finished: bool = False
    failed: bool = False


def _trace(result: RetrievalResult) -> dict:
    return {
        "query": result.query,
        "sub_queries": result.sub_queries,
        "counts": result.counts,
        "timings_ms": {k: round(v, 1) for k, v in result.timings_ms.items()},
        "evidence_score": result.evidence_score,
        "candidates": [c.public() for c in result.candidates],
    }


def _sources(result: RetrievalResult) -> list[dict]:
    return [{"marker": i, **c.public()} for i, c in enumerate(result.candidates, 1)]


def _usage_summary(usages: list[tuple[str, TokenUsage]]) -> dict:
    by_op: dict[str, dict] = {}
    for op, u in usages:
        d = by_op.setdefault(
            op, {"input_tokens": 0, "output_tokens": 0, "provider": u.provider, "model": u.model}
        )
        d["input_tokens"] += u.input_tokens
        d["output_tokens"] += u.output_tokens
    return {
        "input_tokens": sum(u.input_tokens for _, u in usages),
        "output_tokens": sum(u.output_tokens for _, u in usages),
        "total_tokens": sum(u.total for _, u in usages),
        "by_operation": by_op,
    }


async def _session(tenant_id: uuid.UUID) -> AsyncSession:
    db = AsyncSessionLocal()
    await set_tenant_context(db, tenant_id)
    return db


async def _reserve(tenant_id: uuid.UUID, amount: int) -> None:
    """Reserve tokens in a short, separately committed transaction so the
    counter row lock is never held while waiting on a model."""
    async with AsyncSessionLocal() as db:
        await set_tenant_context(db, tenant_id)
        await quota_service.reserve(db, tenant_id, quota_service.TOKENS, amount)
        await db.commit()


async def _settle(tenant_id: uuid.UUID, delta: int) -> None:
    async with AsyncSessionLocal() as db:
        await set_tenant_context(db, tenant_id)
        await quota_service.adjust(db, tenant_id, quota_service.TOKENS, delta)
        await db.commit()


async def _prepare_conversation(
    db: AsyncSession, ctx: AuthContext, req: ChatRequest, kb_ids: list[uuid.UUID]
) -> tuple[Conversation, list[dict]]:
    if req.conversation_id:
        conv = (
            await db.execute(
                select(Conversation).where(
                    Conversation.id == req.conversation_id,
                    Conversation.tenant_id == ctx.tenant.id,
                    Conversation.user_id == ctx.user.id,
                    Conversation.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if conv is None:
            raise NotFoundError("Conversation not found.")
        rows = (
            await db.execute(
                select(Message.role, Message.content)
                .where(Message.conversation_id == conv.id, Message.status == "complete")
                .order_by(Message.created_at.desc())
                .limit(6)
            )
        ).all()
        history = [{"role": r, "content": c} for r, c in reversed(rows)]
    else:
        conv = Conversation(
            tenant_id=ctx.tenant.id,
            user_id=ctx.user.id,
            title=req.message.strip()[:80],
            knowledge_base_ids=[str(k) for k in kb_ids],
        )
        db.add(conv)
        await db.flush()
        history = []
    return conv, history


async def run_chat(res: Resources, app, ctx: AuthContext, req: ChatRequest) -> AsyncIterator[dict]:
    """Answer one question. Yields events (see module docstring).

    Validation errors (unknown KB/conversation, quota) are raised *before*
    the first event so the endpoint can still return a normal HTTP error.
    """
    if ctx.user is None:
        raise DomainError("Chat requires a user session.", status_code=403)
    started = time.perf_counter()
    tenant_id = ctx.tenant.id

    # 1-3: scope, quota, persist user message -----------------------------
    db = await _session(tenant_id)
    try:
        kb_ids = await kb_service.resolve_search_scope(db, ctx, req.knowledge_base_ids)
        conv, history = await _prepare_conversation(db, ctx, req, kb_ids)
        estimate = settings.CONTEXT_TOKEN_BUDGET + settings.LLM_MAX_OUTPUT_TOKENS + 600
        await quota_service.reserve(db, tenant_id, quota_service.TOKENS, estimate)
        user_msg = Message(tenant_id=tenant_id, conversation_id=conv.id, role="user", content=req.message)
        db.add(user_msg)
        await db.commit()
        conv_id = conv.id
    finally:
        await db.close()

    query_id = uuid.uuid4()
    message_id = uuid.uuid4()
    st = _State()
    result: RetrievalResult | None = None
    validated = None
    rewritten = None
    yield {
        "event": "meta",
        "data": {"conversation_id": str(conv_id), "message_id": str(message_id), "query_id": str(query_id)},
    }

    try:
        async with concurrency_slot(app, tenant_id, ctx.user.id):
            with tracer.start_as_current_span(
                "rag.chat", attributes={"tenant.id": str(tenant_id), "query.id": str(query_id)}
            ):
                # 4. rewrite
                question = req.message
                if history:
                    rewritten, resp = await rewrite_with_history(res.llm, req.message, history)
                    if resp is not None:
                        st.usages.append(("llm_rewrite", resp.usage))
                    question = rewritten

                # 5. retrieve
                yield {"event": "status", "data": {"stage": "retrieving"}}
                rdb = await _session(tenant_id)
                try:
                    result = await res.retriever.retrieve(
                        rdb,
                        tenant_id=tenant_id,
                        knowledge_base_ids=kb_ids,
                        question=question,
                        opts=RetrievalOptions(
                            mode=req.mode, rerank=req.rerank, document_ids=req.document_ids
                        ),
                    )
                finally:
                    await rdb.close()
                st.usages.extend(result.usage)
                yield {"event": "sources", "data": _sources(result)}

                # 6. abstain without an LLM call when nothing was retrieved
                if not result.candidates:
                    st.answer = not_found_text(req.message)
                    validated = validate_answer(NO_ANSWER, [], 0.0, settings.MIN_EVIDENCE_SCORE)
                    validated.text = st.answer
                    yield {"event": "token", "data": {"text": st.answer}}
                else:
                    # 7. generate (streamed)
                    yield {"event": "status", "data": {"stage": "generating"}}
                    messages = build_messages(
                        question if rewritten else req.message, result.candidates, history
                    )
                    t0 = time.perf_counter()
                    first = True
                    pending = ""  # held back until we know it isn't the NO_ANSWER marker
                    async for ev in res.llm.stream(messages, operation="llm_answer"):
                        if ev.kind == "provider":
                            st.provider, st.model = ev.meta["provider"], ev.meta["model"]
                            yield {"event": "provider", "data": ev.meta}
                        elif ev.kind == "token":
                            if first:
                                llm_ttft.record(
                                    (time.perf_counter() - t0) * 1000, {"provider": st.provider or ""}
                                )
                                first = False
                            st.answer += ev.text
                            if len(st.answer) <= len(NO_ANSWER) + 1:
                                pending += ev.text
                                continue
                            if pending:
                                if st.answer.lstrip().startswith(NO_ANSWER):
                                    pending = ""
                                    continue
                                ev_text, pending = pending + ev.text, ""
                            else:
                                ev_text = ev.text
                            if not st.answer.lstrip().startswith(NO_ANSWER):
                                yield {"event": "token", "data": {"text": ev_text}}
                        elif ev.kind == "done" and ev.usage:
                            st.usages.append(("llm_answer", ev.usage))
                    if pending and not st.answer.lstrip().startswith(NO_ANSWER):
                        yield {"event": "token", "data": {"text": pending}}

                    # 8. validate
                    validated = validate_answer(
                        st.answer, result.candidates, result.evidence_score, settings.MIN_EVIDENCE_SCORE
                    )
                    if validated.abstained:
                        validated.text = localize_abstention(validated.text, req.message)
                st.finished = True
    except BaseException as exc:
        if not isinstance(exc, (anyio.get_cancelled_exc_class(), GeneratorExit)):
            st.failed = True
            logger.warning("Chat failed", extra={"error": type(exc).__name__, "query_id": str(query_id)})
            code = getattr(exc, "code", None) or "internal_error"
            message = getattr(exc, "detail", None) or "The answer could not be generated."
            if isinstance(exc, DomainError) and exc.status_code == 429:
                code = "rate_limited"
            # Persist first, then report (the finally below runs after this yield
            # only if the consumer keeps iterating, so save inside the shield).
            with anyio.CancelScope(shield=True):
                await _persist(
                    tenant_id,
                    ctx,
                    conv_id,
                    message_id,
                    query_id,
                    req,
                    st,
                    result,
                    None,
                    rewritten,
                    estimate,
                    started,
                )
            yield {
                "event": "error",
                "data": {"code": code, "message": message, "message_id": str(message_id)},
            }
            return
        # cancellation / disconnect
        with anyio.CancelScope(shield=True):
            await _persist(
                tenant_id,
                ctx,
                conv_id,
                message_id,
                query_id,
                req,
                st,
                result,
                None,
                rewritten,
                estimate,
                started,
            )
        raise

    with anyio.CancelScope(shield=True):
        latency = await _persist(
            tenant_id,
            ctx,
            conv_id,
            message_id,
            query_id,
            req,
            st,
            result,
            validated,
            rewritten,
            estimate,
            started,
        )
    yield {
        "event": "done",
        "data": {
            "message_id": str(message_id),
            "conversation_id": str(conv_id),
            "query_id": str(query_id),
            "answer": validated.text,
            "citations": validated.citations,
            "grounding_status": validated.grounding_status,
            "support_ratio": validated.support_ratio,
            "removed_citation_markers": validated.removed_markers,
            "provider": st.provider,
            "model": st.model,
            "rewritten_query": rewritten,
            "usage": _usage_summary(st.usages),
            "latency_ms": latency,
            "retrieval": {
                "timings_ms": _trace(result)["timings_ms"],
                "counts": result.counts,
                "evidence_score": result.evidence_score,
            },
        },
    }


async def _persist(
    tenant_id,
    ctx,
    conv_id,
    message_id,
    query_id,
    req,
    st: _State,
    result,
    validated,
    rewritten,
    estimate,
    started,
) -> int:
    """Save the assistant message, citations and usage; settle the quota. Never raises."""
    latency = int((time.perf_counter() - started) * 1000)
    status = "complete" if st.finished and validated else ("failed" if st.failed else "interrupted")
    try:
        async with AsyncSessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            in_tokens = sum(u.input_tokens for op, u in st.usages if op.startswith("llm"))
            out_tokens = sum(u.output_tokens for op, u in st.usages if op.startswith("llm"))
            db.add(
                Message(
                    id=message_id,
                    tenant_id=tenant_id,
                    conversation_id=conv_id,
                    role="assistant",
                    content=validated.text if validated else st.answer,
                    status=status,
                    grounding_status=validated.grounding_status if validated else None,
                    rewritten_query=rewritten,
                    provider=st.provider,
                    model=st.model,
                    prompt_version=PROMPT_VERSION,
                    input_tokens=in_tokens,
                    output_tokens=out_tokens,
                    latency_ms=latency,
                    retrieval_trace=_trace(result) if result else {},
                )
            )
            await db.flush()
            for c in validated.citations if validated else []:
                db.add(
                    Citation(
                        tenant_id=tenant_id,
                        message_id=message_id,
                        marker=c["marker"],
                        chunk_id=uuid.UUID(c["chunk_id"]),
                        document_id=uuid.UUID(c["document_id"]),
                        document_name=c["document_name"][:255],
                        page_start=c["page_start"],
                        page_end=c["page_end"],
                        section_path=c["section"],
                        score=c["score"],
                    )
                )
            for op, usage in st.usages:
                await usage_service.record(
                    db,
                    tenant_id=tenant_id,
                    usage=usage,
                    operation=op,
                    user_id=ctx.user.id,
                    conversation_id=conv_id,
                    message_id=message_id,
                    query_id=query_id,
                    count_against_quota=True,
                )
            await quota_service.adjust(db, tenant_id, quota_service.TOKENS, -estimate)
            await db.execute(
                update(Conversation).where(Conversation.id == conv_id).values(updated_at=func.now())
            )
            await db.commit()
    except Exception as exc:
        logger.error(
            "Persisting chat result failed", extra={"error": type(exc).__name__, "query_id": str(query_id)}
        )
    if validated:
        answers.add(1, {"grounding": validated.grounding_status, "provider": st.provider or "none"})
        if validated.abstained:
            abstentions.add(1)
    return latency


async def search(
    db: AsyncSession,
    res: Resources,
    ctx: AuthContext,
    *,
    query: str,
    kb_ids,
    document_ids,
    languages,
    mode,
    rerank,
    top_k,
    rerank_candidates=None,
    sparse_weight=None,
) -> dict:
    """Retrieval only (no LLM). Usage (query embedding, rerank) is recorded.

    Returns the ranked top ``top_k`` without the chat context-token budget
    (that budget is a generation concern, not a ranking one).
    """
    scope = await kb_service.resolve_search_scope(db, ctx, kb_ids)
    query_id = uuid.uuid4()
    await _reserve(ctx.tenant.id, 1000)
    try:
        result = await res.retriever.retrieve(
            db,
            tenant_id=ctx.tenant.id,
            knowledge_base_ids=scope,
            question=query,
            opts=RetrievalOptions(
                mode=mode,
                rerank=rerank,
                final_top_k=top_k,
                rerank_candidates=max(rerank_candidates or settings.RERANK_CANDIDATES, top_k),
                sparse_weight=sparse_weight,
                context_token_budget=10**9,
                document_ids=document_ids,
                languages=languages,
                parent_expansion=False,
            ),
        )
    finally:
        with anyio.CancelScope(shield=True):
            await _settle(ctx.tenant.id, -1000)
    for op, usage in result.usage:
        await usage_service.record(
            db,
            tenant_id=ctx.tenant.id,
            usage=usage,
            operation=f"search_{op}",
            user_id=ctx.user.id if ctx.user else None,
            query_id=query_id,
        )
    await db.commit()
    return {
        "query_id": str(query_id),
        "query": result.query,
        "sub_queries": result.sub_queries,
        "results": _sources(result),
        "counts": result.counts,
        "timings_ms": {k: round(v, 1) for k, v in result.timings_ms.items()},
        "usage": _usage_summary(result.usage),
    }
