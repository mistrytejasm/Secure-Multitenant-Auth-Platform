"""Search, chat (JSON and Server-Sent Events) and conversation history."""

import json
import uuid

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_user_context, require_permission
from app.api.v1.endpoints.knowledge_bases import get_resources
from app.core.exceptions import DomainError, NotFoundError
from app.core.resources import Resources
from app.db.session import get_db
from app.models.rag import Citation, Conversation, Message
from app.ratelimit.policies import enforce
from app.schemas.rag import ChatIn, ConversationOut, SearchIn
from app.services import chat_service
from app.services.chat_service import ChatRequest

router = APIRouter(tags=["Search & chat"])


async def _chat_user(ctx: AuthContext = Depends(require_permission("chat:use"))) -> AuthContext:
    return await get_user_context(ctx)


@router.post("/search")
async def search(
    body: SearchIn,
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(require_permission("chat:use")),
    db: AsyncSession = Depends(get_db),
    res: Resources = Depends(get_resources),
):
    """Retrieval only (no LLM): ranked chunks with dense/sparse/RRF/rerank scores."""
    await enforce("query", request, response, ctx)
    return await chat_service.search(
        db,
        res,
        ctx,
        query=body.query,
        kb_ids=body.knowledge_base_ids,
        document_ids=body.document_ids,
        languages=body.languages,
        mode=body.mode,
        rerank=body.rerank,
        top_k=body.top_k,
        rerank_candidates=body.rerank_candidates,
        sparse_weight=body.sparse_weight,
    )


def _request(body: ChatIn) -> ChatRequest:
    return ChatRequest(
        message=body.message,
        conversation_id=body.conversation_id,
        knowledge_base_ids=body.knowledge_base_ids,
        document_ids=body.document_ids,
        mode=body.mode,
        rerank=body.rerank,
    )


@router.post("/chat")
async def chat(
    body: ChatIn,
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(_chat_user),
    res: Resources = Depends(get_resources),
):
    """Ask a question and get the complete grounded answer as JSON."""
    await enforce("query", request, response, ctx)
    sources, done, error = [], None, None
    async for ev in chat_service.run_chat(res, request.app, ctx, _request(body)):
        if ev["event"] == "sources":
            sources = ev["data"]
        elif ev["event"] == "done":
            done = ev["data"]
        elif ev["event"] == "error":
            error = ev["data"]
    if error:
        raise DomainError(
            error["message"], status_code=429 if error["code"] == "rate_limited" else 502, code=error["code"]
        )
    return {**done, "sources": sources}


def _sse(event: str, data) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n".encode()


@router.post("/chat/stream")
async def chat_stream(
    body: ChatIn,
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(_chat_user),
    res: Resources = Depends(get_resources),
):
    """Stream the answer as Server-Sent Events (``text/event-stream``).

    Events: ``meta``, ``status``, ``sources``, ``provider``, ``token`` (many),
    then ``done`` or ``error``. Errors found before streaming starts (unknown
    KB, quota exceeded, rate limited) are ordinary HTTP errors instead.
    """
    await enforce("query", request, response, ctx)
    gen = chat_service.run_chat(res, request.app, ctx, _request(body))
    first = await anext(gen)  # runs scope/quota checks; raises HTTP errors here

    async def stream():
        try:
            yield _sse(first["event"], first["data"])
            async for ev in gen:
                yield _sse(ev["event"], ev["data"])
        finally:
            await gen.aclose()

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            **{k: v for k, v in response.headers.items() if k.lower().startswith("x-ratelimit")},
        },
    )


# --------------------------------------------------------------- conversations
async def _own_conversation(db: AsyncSession, ctx: AuthContext, conversation_id: uuid.UUID) -> Conversation:
    conv = (
        await db.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.tenant_id == ctx.tenant.id,
                Conversation.user_id == ctx.user.id,
                Conversation.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if conv is None:
        raise NotFoundError("Conversation not found.")
    return conv


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(
    limit: int = Query(default=50, ge=1, le=200),
    ctx: AuthContext = Depends(_chat_user),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        (
            await db.execute(
                select(Conversation)
                .where(
                    Conversation.tenant_id == ctx.tenant.id,
                    Conversation.user_id == ctx.user.id,
                    Conversation.deleted_at.is_(None),
                )
                .order_by(Conversation.updated_at.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return [ConversationOut.model_validate(c) for c in rows]


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: uuid.UUID,
    ctx: AuthContext = Depends(_chat_user),
    db: AsyncSession = Depends(get_db),
):
    conv = await _own_conversation(db, ctx, conversation_id)
    messages = (
        (
            await db.execute(
                select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
            )
        )
        .scalars()
        .all()
    )
    citations = (
        (
            await db.execute(
                select(Citation)
                .where(Citation.message_id.in_([m.id for m in messages]))
                .order_by(Citation.marker)
            )
        )
        .scalars()
        .all()
        if messages
        else []
    )
    by_msg: dict[uuid.UUID, list] = {}
    for c in citations:
        by_msg.setdefault(c.message_id, []).append(
            {
                "marker": c.marker,
                "chunk_id": str(c.chunk_id),
                "document_id": str(c.document_id),
                "document_name": c.document_name,
                "page_start": c.page_start,
                "page_end": c.page_end,
                "section": c.section_path,
                "score": c.score,
            }
        )
    return {
        **ConversationOut.model_validate(conv).model_dump(mode="json"),
        "messages": [
            {
                "id": str(m.id),
                "role": m.role,
                "content": m.content,
                "status": m.status,
                "grounding_status": m.grounding_status,
                "provider": m.provider,
                "model": m.model,
                "input_tokens": m.input_tokens,
                "output_tokens": m.output_tokens,
                "latency_ms": m.latency_ms,
                "created_at": m.created_at,
                "citations": by_msg.get(m.id, []),
                "retrieval": {
                    k: m.retrieval_trace.get(k)
                    for k in ("query", "sub_queries", "counts", "timings_ms", "evidence_score")
                }
                if m.retrieval_trace
                else None,
            }
            for m in messages
        ],
    }


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: uuid.UUID,
    ctx: AuthContext = Depends(_chat_user),
    db: AsyncSession = Depends(get_db),
):
    from datetime import UTC, datetime

    conv = await _own_conversation(db, ctx, conversation_id)
    conv.deleted_at = datetime.now(UTC)
    await db.commit()
