"""Dead-letter queue (DLQ) operations.

When a task fails permanently (bad file, retries exhausted, poison message),
the worker rejects the message *without requeue*. Every work queue was
declared with ``x-dead-letter-exchange=rag.dlx``, so RabbitMQ moves the
message to ``<queue>.dlq`` instead of dropping it, adding an ``x-death``
header (original queue, reason, count, time). Nothing is lost silently.

Usage::

    python -m app.workers.dlq stats                     # depth of every DLQ
    python -m app.workers.dlq peek ingest.embed.dlq 5   # look without removing
    python -m app.workers.dlq replay ingest.embed.dlq   # retry the documents
    python -m app.workers.dlq purge ingest.embed.dlq    # discard (after review)

``replay`` does not blindly re-publish the old message: the document is
FAILED, so a re-delivered stage message would be skipped by the state
machine. Instead it calls :func:`document_service.retry_document`, which
resumes the document at its failed stage through the outbox. Messages for
deleted documents or non-retryable failures (corrupt/duplicate files) are
reported and left in the DLQ unless ``--discard-unretryable`` is given.
"""

import argparse
import asyncio
import json
import uuid
from urllib.parse import unquote, urlparse

import amqp
import httpx

from app.core.config import settings
from app.core.exceptions import ConflictError
from app.db.session import make_engine, make_session_factory, set_system_context
from app.models.rag import Document
from app.services import document_service
from app.workers.celery_app import QUEUE_NAMES

DLQS = [f"{q}.dlq" for q in QUEUE_NAMES]


def _connect() -> amqp.Connection:
    u = urlparse(settings.CELERY_BROKER_URL)
    vhost = unquote(u.path[1:]) if u.path and u.path != "/" else "/"
    conn = amqp.Connection(
        host=f"{u.hostname}:{u.port or 5672}",
        userid=unquote(u.username or "guest"),
        password=unquote(u.password or "guest"),
        virtual_host=vhost or "/",
    )
    conn.connect()
    return conn


def _decode(msg) -> dict:
    """Celery protocol 2: task name in headers, body = [args, kwargs, embed]."""
    headers = msg.headers or {}
    try:
        _args, kwargs, _embed = json.loads(msg.body)
    except Exception:
        kwargs = {}
    death = (headers.get("x-death") or [{}])[0]
    return {
        "task": headers.get("task"),
        "task_id": headers.get("id"),
        "kwargs": kwargs,
        "retries": headers.get("retries"),
        "dead_lettered_from": death.get("queue"),
        "reason": death.get("reason"),
        "count": death.get("count"),
        "time": str(death.get("time")),
    }


def stats() -> dict[str, int]:
    r = httpx.get(
        f"{settings.RABBITMQ_MANAGEMENT_URL}/api/queues/%2F",
        auth=(settings.RABBITMQ_MANAGEMENT_USER, settings.RABBITMQ_MANAGEMENT_PASSWORD),
        timeout=5,
    )
    r.raise_for_status()
    return {q["name"]: q.get("messages", 0) for q in r.json() if q["name"].endswith(".dlq")}


def peek(queue: str, n: int) -> list[dict]:
    conn = _connect()
    ch = conn.channel()
    out, tags = [], []
    try:
        for _ in range(n):
            msg = ch.basic_get(queue, no_ack=False)
            if msg is None:
                break
            out.append(_decode(msg))
            tags.append(msg.delivery_tag)
    finally:
        for t in tags:
            ch.basic_reject(t, requeue=True)  # put back: peek never removes
        conn.close()
    return out


async def _retry(document_id: str) -> str:
    engine = make_engine(pooled=False)
    try:
        async with make_session_factory(engine)() as db:
            await set_system_context(db)
            doc = await db.get(Document, uuid.UUID(document_id))
            if doc is None or doc.deleted_at is not None:
                return "gone"
            if doc.status != "FAILED":
                return f"skipped ({doc.status})"
            try:
                stage = await document_service.retry_document(db, doc)
            except ConflictError:
                return f"unretryable ({doc.error_code})"
            await db.commit()
            return f"requeued at {stage}"
    finally:
        await engine.dispose()


def replay(queue: str, discard_unretryable: bool = False, limit: int = 10_000) -> list[tuple[str, str]]:
    conn = _connect()
    ch = conn.channel()
    results, keep = [], []
    try:
        for _ in range(limit):
            msg = ch.basic_get(queue, no_ack=False)
            if msg is None:
                break
            info = _decode(msg)
            doc_id = info["kwargs"].get("document_id")
            outcome = asyncio.run(_retry(doc_id)) if doc_id else "no document id"
            results.append((doc_id or "-", outcome))
            done = outcome.startswith(("requeued", "gone", "skipped")) or discard_unretryable
            if done:
                ch.basic_ack(msg.delivery_tag)
            else:
                keep.append(msg.delivery_tag)
    finally:
        for t in keep:
            ch.basic_reject(t, requeue=True)
        conn.close()
    return results


def purge(queue: str) -> int:
    conn = _connect()
    try:
        return conn.channel().queue_purge(queue) or 0
    finally:
        conn.close()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("stats")
    pk = sub.add_parser("peek")
    pk.add_argument("queue", choices=DLQS)
    pk.add_argument("n", type=int, nargs="?", default=10)
    rp = sub.add_parser("replay")
    rp.add_argument("queue", choices=DLQS)
    rp.add_argument("--discard-unretryable", action="store_true")
    pg = sub.add_parser("purge")
    pg.add_argument("queue", choices=DLQS)
    a = p.parse_args()
    if a.cmd == "stats":
        print(json.dumps(stats(), indent=2))
    elif a.cmd == "peek":
        print(json.dumps(peek(a.queue, a.n), indent=2, default=str))
    elif a.cmd == "replay":
        for doc_id, outcome in replay(a.queue, a.discard_unretryable):
            print(f"{doc_id}  {outcome}")
    elif a.cmd == "purge":
        print(f"purged {purge(a.queue)} messages")


if __name__ == "__main__":
    main()
