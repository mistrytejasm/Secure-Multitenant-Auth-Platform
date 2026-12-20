"""Celery tasks: thin wrappers that run an async pipeline stage and decide
what to do with failures.

Failure handling for every ingestion task::

    PermanentError (bad file, duplicate, quota)  -> document FAILED,
                                                    message rejected -> DLQ
    other exception, retries left                -> retry with exponential
                                                    backoff + jitter
    other exception, retries exhausted           -> document FAILED -> DLQ
    worker process killed mid-task               -> message redelivered
                                                    (acks_late); the stage is
                                                    idempotent so re-running is safe

Poison-message guard: a message that crashes the worker *process* (e.g. a
parser segfault) would be redelivered forever because no Python code runs to
count retries. ``ingestion_jobs.attempts`` is incremented when a stage
*starts*, so the next delivery sees the count and fails the document once it
exceeds ``TASK_MAX_RETRIES + 2``.

Each task runs its coroutine with ``asyncio.run``: Celery prefork workers are
synchronous processes; a fresh event loop per task keeps asyncpg/httpx
connections bound to the loop that created them.
"""

import asyncio
import logging
import random
import uuid
from contextlib import asynccontextmanager

from celery import Task
from celery.exceptions import Reject, SoftTimeLimitExceeded
from sqlalchemy import select

from app.core.config import settings
from app.core.faults import InjectedPermanentError
from app.core.metrics import queue_wait_time, stage_failures, tracer
from app.core.resources import build_resources, close_resources
from app.db.session import make_engine, make_session_factory, set_system_context
from app.ingestion import pipeline
from app.models.rag import IngestionJob
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@asynccontextmanager
async def task_session():
    """A session on a short-lived engine owned by the current event loop.

    Every task invocation runs in its own ``asyncio.run`` loop (and, with the
    threads pool used on Windows, in its own thread). asyncpg connections and
    SQLAlchemy's engine internals are bound to the loop that created them, so
    a module-level engine shared between tasks fails with "bound to a
    different event loop". With NullPool an engine is just a factory, so
    creating one per task costs nothing extra.
    """
    engine = make_engine(pooled=False)
    try:
        async with make_session_factory(engine)() as db:
            yield db
    finally:
        await engine.dispose()


def backoff_seconds(retries: int) -> float:
    """Exponential backoff with full jitter: random in [1, min(300, 5 * 2^n)]."""
    return random.uniform(1, min(300.0, 5.0 * 2**retries))  # noqa: S311  # nosec B311


async def _attempts(ctx: pipeline.StageContext, stage: str) -> int:
    async with task_session() as db:
        await set_system_context(db)
        return (
            await db.execute(
                select(IngestionJob.attempts).where(
                    IngestionJob.document_id == ctx.document_id,
                    IngestionJob.version == ctx.version,
                    IngestionJob.stage == stage,
                )
            )
        ).scalar() or 0


async def _execute_stage(
    stage: str, ctx: pipeline.StageContext, retries: int
) -> tuple[str, str | None, str | None]:
    """Run one stage in a single event loop. Returns ``(outcome, code, message)``,
    outcome in ok / permanent / transient / exhausted / poison."""
    if await _attempts(ctx, stage) > settings.TASK_MAX_RETRIES + 2:
        async with task_session() as db:
            await pipeline.fail_document(
                db, ctx, stage, "poison_message", "Processing repeatedly crashed the worker."
            )
        return "poison", "poison_message", None
    res = build_resources()
    try:
        async with task_session() as db:
            try:
                await pipeline.STAGES[stage](db, res, ctx)
                return "ok", None, None
            except pipeline.PermanentError as exc:
                await pipeline.fail_document(db, ctx, stage, exc.code, str(exc))
                return "permanent", exc.code, str(exc)
            except InjectedPermanentError as exc:
                await pipeline.fail_document(db, ctx, stage, "injected_permanent", str(exc))
                return "permanent", "injected_permanent", str(exc)
            except Exception as exc:
                message = (
                    "Stage exceeded its time limit."
                    if isinstance(exc, SoftTimeLimitExceeded)
                    else f"{type(exc).__name__}: {str(exc)[:500]}"
                )
                logger.warning(
                    "Stage error", exc_info=True, extra={"stage": stage, "document_id": str(ctx.document_id)}
                )
                if retries >= settings.TASK_MAX_RETRIES:
                    await pipeline.fail_document(db, ctx, stage, "retries_exhausted", message)
                    return "exhausted", "retries_exhausted", message
                await pipeline.record_retry(db, ctx, stage, message)
                return "transient", type(exc).__name__, message
    finally:
        await close_resources(res)


def run_stage(task: Task, stage: str, kwargs: dict) -> None:
    ctx = pipeline.StageContext(
        document_id=uuid.UUID(kwargs["document_id"]),
        tenant_id=uuid.UUID(kwargs["tenant_id"]),
        version=int(kwargs["version"]),
        task_id=task.request.id,
        enqueued_at=kwargs.get("enqueued_at"),
    )
    wait = pipeline.queue_wait_ms(ctx.enqueued_at)
    if wait is not None and task.request.retries == 0:
        queue_wait_time.record(wait, {"stage": stage})

    with tracer.start_as_current_span(
        f"ingest.{stage}", attributes={"document.id": str(ctx.document_id), "stage": stage}
    ):
        outcome, code, message = asyncio.run(_execute_stage(stage, ctx, task.request.retries))
    if outcome == "ok":
        return
    if outcome == "transient":
        stage_failures.add(1, {"stage": stage, "kind": "transient"})
        countdown = backoff_seconds(task.request.retries)
        logger.warning(
            "Transient stage failure, retrying",
            extra={
                "stage": stage,
                "document_id": str(ctx.document_id),
                "retry_in_s": round(countdown, 1),
                "error": code,
            },
        )
        raise task.retry(countdown=countdown, max_retries=settings.TASK_MAX_RETRIES)
    # permanent / exhausted / poison: document is FAILED; dead-letter the message.
    stage_failures.add(1, {"stage": stage, "kind": outcome})
    logger.warning(
        "Stage failed permanently", extra={"stage": stage, "document_id": str(ctx.document_id), "code": code}
    )
    raise Reject(code, requeue=False)


def _make_stage_task(name: str, stage: str):
    @celery_app.task(bind=True, name=name, acks_late=True, max_retries=settings.TASK_MAX_RETRIES)
    def _task(self: Task, **kwargs) -> None:
        run_stage(self, stage, kwargs)

    return _task


validate = _make_stage_task("ingest.validate", "validate")
extract = _make_stage_task("ingest.extract", "extract")
extract_ocr = _make_stage_task("ingest.extract_ocr", "extract")  # same stage, OCR-capable queue
chunk = _make_stage_task("ingest.chunk", "chunk")
embed = _make_stage_task("ingest.embed", "embed")
index = _make_stage_task("ingest.index", "index")


@celery_app.task(bind=True, name="maintenance.delete_document", acks_late=True, max_retries=10)
def delete_document(self: Task, document_id: str, tenant_id: str, **_) -> None:
    async def run():
        res = build_resources()
        try:
            async with task_session() as db:
                await pipeline.delete_document_data(db, res, uuid.UUID(tenant_id), uuid.UUID(document_id))
        finally:
            await close_resources(res)

    try:
        asyncio.run(run())
    except Exception as exc:
        raise self.retry(exc=exc, countdown=backoff_seconds(self.request.retries)) from None


@celery_app.task(name="maintenance.reconcile", acks_late=True)
def reconcile() -> dict:
    from app.workers.reconciliation import run_reconciliation

    async def run():
        res = build_resources()
        try:
            async with task_session() as db:
                return await run_reconciliation(db, res)
        finally:
            await close_resources(res)

    return asyncio.run(run())
