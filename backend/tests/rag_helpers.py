"""Helpers for RAG integration tests.

``drain`` is an *inline relay*: it does what the outbox relay + RabbitMQ +
Celery do, in-process and deterministically - take pending outbox events,
mark them published, run the real task body (``tasks._execute_stage``) and
apply Celery's retry policy (transient -> run again with retries+1, up to
``TASK_MAX_RETRIES``; permanent/exhausted -> stop). Everything else is real:
PostgreSQL (RLS), Qdrant, MinIO, Redis, the extraction/chunking code.

The broker path itself (relay -> RabbitMQ -> Celery worker -> DLQ) is
exercised by the live end-to-end run and the DLQ tests.
"""

import hashlib
import uuid

import httpx
from sqlalchemy import text

from app.core.config import settings
from app.ingestion import pipeline
from tests.helpers import API

TASK_STAGE = {
    "ingest.validate": "validate",
    "ingest.extract": "extract",
    "ingest.extract_ocr": "extract",
    "ingest.chunk": "chunk",
    "ingest.embed": "embed",
    "ingest.index": "index",
}

POLICY_MD = """# Expense Policy

## Hotels
Employees may book hotels up to 180 USD per night in tier-1 cities. Other cities allow 120 USD.

## Meals
The daily meal allowance is 55 USD. Alcohol is never reimbursed.

| Item | Limit |
|------|-------|
| Taxi | 40 USD per day |
| Train | first class above 4 hours |
"""

SECURITY_HTML = """<html><body><h1>Security Rules</h1><h2>Passwords</h2>
<p>Passwords must contain at least fourteen characters and rotate every ninety days.</p>
<h2>Laptops</h2><p>Laptops require full disk encryption and a screen lock after five minutes.</p></body></html>"""


async def drain(admin_engine, max_events: int = 200) -> list[tuple[str, str, str | None]]:
    """Process pending outbox events until none are left. Returns
    ``[(task_name, outcome, code), ...]`` in execution order."""
    from app.workers import tasks

    log = []
    for _ in range(max_events):
        async with admin_engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "UPDATE outbox_events SET status='published', published_at=now() WHERE id = ("
                        " SELECT id FROM outbox_events WHERE status='pending' ORDER BY created_at LIMIT 1"
                        " FOR UPDATE SKIP LOCKED) RETURNING id, task_name, payload"
                    )
                )
            ).first()
        if row is None:
            return log
        event_id, task_name, payload = row
        if task_name == "maintenance.delete_document":
            outcome = await _run_delete(payload)
            log.append((task_name, outcome, None))
            continue
        stage = TASK_STAGE[task_name]
        # task_id = outbox event id, exactly like the relay (send_task(task_id=event.id))
        ctx = pipeline.StageContext(
            uuid.UUID(payload["document_id"]),
            uuid.UUID(payload["tenant_id"]),
            int(payload["version"]),
            task_id=str(event_id),
        )
        retries = 0
        while True:
            outcome, code, _ = await tasks._execute_stage(stage, ctx, retries)
            log.append((task_name, outcome, code))
            if outcome != "transient":
                break
            retries += 1  # Celery would wait backoff_seconds(retries) here
    raise AssertionError("outbox did not drain")


async def _run_delete(payload: dict) -> str:
    from app.core.resources import build_resources, close_resources
    from app.workers.tasks import task_session

    for _attempt in range(5):
        res = build_resources()
        try:
            async with task_session() as db:
                await pipeline.delete_document_data(
                    db, res, uuid.UUID(payload["tenant_id"]), uuid.UUID(payload["document_id"])
                )
            return "ok"
        except Exception:  # noqa: S112 - retried like the Celery task
            continue
        finally:
            await close_resources(res)
    return "exhausted"


def file_spec(name: str, data: bytes, content_type: str, with_hash: bool = True) -> dict:
    spec = {"client_ref": name, "filename": name, "size_bytes": len(data), "content_type": content_type}
    if with_hash:
        spec["sha256"] = hashlib.sha256(data).hexdigest()
    return spec


async def create_kb(client, h: dict, name: str | None = None, **kw) -> dict:
    r = await client.post(
        f"{API}/knowledge-bases", headers=h, json={"name": name or f"KB {uuid.uuid4().hex[:6]}", **kw}
    )
    assert r.status_code == 201, r.text
    return r.json()


async def upload(
    client,
    h: dict,
    kb_id: str,
    files: list[tuple[str, bytes, str]],
    *,
    put: bool = True,
    put_override: dict | None = None,
) -> dict:
    """Register a batch, PUT each file to the presigned URL (real MinIO), complete it."""
    r = await client.post(
        f"{API}/knowledge-bases/{kb_id}/batches",
        headers=h,
        json={"files": [file_spec(n, d, ct) for n, d, ct in files]},
    )
    assert r.status_code == 201, r.text
    batch = r.json()
    async with httpx.AsyncClient(timeout=30) as s3:
        for item, (name, data, _) in zip(batch["items"], files, strict=True):
            if item["status"] != "upload_required" or not put:
                continue
            body = (put_override or {}).get(name, data)
            pr = await s3.put(item["upload"]["url"], content=body, headers=item["upload"]["headers"])
            assert pr.status_code == 200, pr.text
    done = await client.post(f"{API}/batches/{batch['batch_id']}/complete", headers=h, json={})
    assert done.status_code == 200, done.text
    batch["complete"] = done.json()
    batch["ids"] = {i["filename"]: i.get("document_id") for i in batch["items"]}
    return batch


async def qdrant_count(resources, document_id: str, version: int | None = None) -> int:
    from qdrant_client import models

    must = [models.FieldCondition(key="document_id", match=models.MatchValue(value=document_id))]
    if version is not None:
        must.append(models.FieldCondition(key="version", match=models.MatchValue(value=version)))
    res = await resources.qdrant.count(
        resources.store.collection, count_filter=models.Filter(must=must), exact=True
    )
    return res.count


async def chunk_rows(db_exec, document_id: str, version: int | None = None) -> int:
    sql = "SELECT count(*) FROM document_chunks WHERE document_id = :d"
    params = {"d": document_id}
    if version is not None:
        sql += " AND version = :v"
        params["v"] = version
    return (await db_exec(sql, **params))[0][0]


async def doc_row(db_exec, document_id: str) -> dict:
    row = await db_exec(
        "SELECT status, error_code, current_version, indexed_version, chunk_count, coverage_ratio, language "
        "FROM documents WHERE id = :d",
        d=document_id,
    )
    keys = [
        "status",
        "error_code",
        "current_version",
        "indexed_version",
        "chunk_count",
        "coverage_ratio",
        "language",
    ]
    return dict(zip(keys, row[0], strict=True))


_ = settings
