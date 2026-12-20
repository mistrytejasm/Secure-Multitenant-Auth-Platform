"""Ingestion pipeline: happy path, failure scenarios and PostgreSQL <-> Qdrant consistency.

Each test injects a real failure at a precise point (see app/core/faults.py)
into the real pipeline running against real PostgreSQL, Qdrant, MinIO and
Redis, then checks that the system ends in a correct, consistent state.
"""

import uuid

import pytest
from qdrant_client import models

from app.core.faults import arm, disarm_all
from app.core.resources import build_resources, close_resources
from app.workers.reconciliation import run_reconciliation
from app.workers.tasks import task_session
from tests.helpers import API, signup
from tests.rag_helpers import (
    POLICY_MD,
    SECURITY_HTML,
    chunk_rows,
    create_kb,
    doc_row,
    drain,
    qdrant_count,
    upload,
)

MD = ("expense_policy.md", POLICY_MD.encode(), "text/markdown")
HTML = ("security.html", SECURITY_HTML.encode(), "text/html")


@pytest.fixture(autouse=True)
async def _no_faults(redis_client):
    await disarm_all(redis_client)
    yield
    await disarm_all(redis_client)


async def _search(client, h, query: str, kb_id: str) -> list[dict]:
    r = await client.post(
        f"{API}/search", headers=h, json={"query": query, "knowledge_base_ids": [kb_id], "top_k": 5}
    )
    assert r.status_code == 200, r.text
    return r.json()["results"]


async def _consistent(db_exec, resources, doc_id: str) -> None:
    """The invariant every scenario must end in: served version's chunk rows
    in PostgreSQL == its points in Qdrant, and no points of other versions."""
    d = await doc_row(db_exec, doc_id)
    v = d["indexed_version"]
    assert v is not None
    assert (
        await chunk_rows(db_exec, doc_id, v)
        == await qdrant_count(resources, doc_id, v)
        == d["chunk_count"]
        > 0
    )
    assert await qdrant_count(resources, doc_id) == d["chunk_count"], "stale versions left in Qdrant"


async def _setup(client, tag: str, files=(MD, HTML)):
    acct = await signup(client, tag)
    kb = await create_kb(client, acct.h)
    batch = await upload(client, acct.h, kb["id"], list(files))
    return acct, kb, batch


# ---------------------------------------------------------------- happy path
async def test_pipeline_happy_path_is_consistent_and_searchable(client, admin_engine, db_exec, resources):
    acct, kb, batch = await _setup(client, "happy")
    assert len(batch["complete"]["queued"]) == 2
    log = await drain(admin_engine)
    assert [o for _, o, _ in log] == ["ok"] * 10  # 5 stages x 2 documents
    for doc_id in batch["ids"].values():
        d = await doc_row(db_exec, doc_id)
        assert d["status"] == "COMPLETED" and d["coverage_ratio"] == 1.0
        await _consistent(db_exec, resources, doc_id)
    hits = await _search(client, acct.h, "hotel limit tier-1 cities", kb["id"])
    assert hits and hits[0]["document_name"] == "expense_policy.md"
    usage = (
        await client.get(f"{API}/usage/documents/{batch['ids']['expense_policy.md']}", headers=acct.h)
    ).json()
    assert usage["by_operation"]["embed_document"]["calls"] == 1 and usage["totals"]["input_tokens"] > 0


# ------------------------------------------------------- transient failures
async def test_embedding_failure_is_retried_then_succeeds(
    client, admin_engine, db_exec, resources, redis_client
):
    """Embedding model down twice (e.g. Ollama restarting): retried with
    backoff, the third attempt succeeds; quota reflects only real usage."""
    acct = await signup(client, "embfail")
    kb = await create_kb(client, acct.h)
    await arm(redis_client, "embed.call", "transient", 2)
    batch = await upload(client, acct.h, kb["id"], [MD])
    log = await drain(admin_engine)
    assert [o for t, o, _ in log if t == "ingest.embed"] == ["transient", "transient", "ok"]
    doc_id = batch["ids"]["expense_policy.md"]
    assert (await doc_row(db_exec, doc_id))["status"] == "COMPLETED"
    await _consistent(db_exec, resources, doc_id)
    job = await db_exec(
        "SELECT attempts, status FROM ingestion_jobs WHERE document_id=:d AND stage='embed'", d=doc_id
    )
    assert tuple(job[0]) == (3, "succeeded")
    # Tokens spent by the failed attempts are not double-charged: recorded usage == quota usage.
    tenant = await db_exec("SELECT tenant_id FROM documents WHERE id=:d", d=doc_id)
    used = await db_exec(
        "SELECT used FROM tenant_usage_counters WHERE tenant_id=:t AND metric='tokens'", t=tenant[0][0]
    )
    recorded = await db_exec(
        "SELECT sum(input_tokens+output_tokens) FROM usage_records WHERE tenant_id=:t", t=tenant[0][0]
    )
    assert used[0][0] == recorded[0][0]


async def test_qdrant_down_exhausts_retries_then_retry_resumes_without_reembedding(
    client, admin_engine, db_exec, resources, redis_client
):
    """Postgres has the chunks, but Qdrant is unreachable for longer than the
    retry budget. The document is FAILED (not silently half-indexed), nothing
    is searchable, and a later retry resumes at the index stage reusing the
    embeddings checkpoint (no second embedding call)."""
    acct = await signup(client, "qdrantdown")
    kb = await create_kb(client, acct.h)
    await arm(redis_client, "qdrant.upsert", "transient", 50)
    batch = await upload(client, acct.h, kb["id"], [MD])
    doc_id = batch["ids"]["expense_policy.md"]
    log = await drain(admin_engine)
    assert [o for t, o, _ in log if t == "ingest.index"][-1] == "exhausted"
    d = await doc_row(db_exec, doc_id)
    assert d["status"] == "FAILED" and d["error_code"] == "retries_exhausted" and d["indexed_version"] is None
    assert await chunk_rows(db_exec, doc_id) > 0 and await qdrant_count(resources, doc_id) == 0
    assert await _search(client, acct.h, "hotel limit", kb["id"]) == []

    await disarm_all(redis_client)  # Qdrant is back
    r = await client.post(f"{API}/documents/{doc_id}/retry", headers=acct.h)
    assert r.status_code == 202 and r.json()["stage"] == "index", r.text
    log = await drain(admin_engine)
    assert [t for t, _, _ in log] == ["ingest.index"]  # resumed at index; nothing re-embedded
    embed_calls = await db_exec(
        "SELECT count(*) FROM usage_records WHERE document_id=:d AND operation='embed_document'", d=doc_id
    )
    assert embed_calls[0][0] == 1
    assert (await doc_row(db_exec, doc_id))["status"] == "COMPLETED"
    await _consistent(db_exec, resources, doc_id)
    assert await _search(client, acct.h, "hotel limit", kb["id"])


async def test_crash_between_qdrant_write_and_postgres_commit(
    client, admin_engine, db_exec, resources, redis_client
):
    """The two-store window: points are in Qdrant but PostgreSQL hasn't marked
    the version as served. Searches must not see the half-finished version,
    and the retry must not create duplicate points."""
    acct = await signup(client, "window")
    kb = await create_kb(client, acct.h)
    await arm(redis_client, "index.after_upsert", "permanent", 1)
    batch = await upload(client, acct.h, kb["id"], [MD])
    doc_id = batch["ids"]["expense_policy.md"]
    await drain(admin_engine)
    d = await doc_row(db_exec, doc_id)
    assert d["status"] == "FAILED" and d["indexed_version"] is None
    assert await qdrant_count(resources, doc_id) == d["chunk_count"]  # points exist...
    assert await _search(client, acct.h, "hotel limit", kb["id"]) == []  # ...but are not served

    await db_exec("UPDATE documents SET error_code='retries_exhausted' WHERE id=:d", d=doc_id)
    assert (await client.post(f"{API}/documents/{doc_id}/retry", headers=acct.h)).status_code == 202
    await drain(admin_engine)
    await _consistent(db_exec, resources, doc_id)  # same deterministic IDs -> no duplicates
    assert await _search(client, acct.h, "hotel limit", kb["id"])


async def test_permanent_failure_is_not_retried_and_not_retryable(
    client, admin_engine, db_exec, redis_client
):
    acct = await signup(client, "perm")
    kb = await create_kb(client, acct.h)
    await arm(redis_client, "stage.extract", "permanent", 1)
    batch = await upload(client, acct.h, kb["id"], [MD])
    doc_id = batch["ids"]["expense_policy.md"]
    log = await drain(admin_engine)
    assert [(t, o) for t, o, _ in log] == [("ingest.validate", "ok"), ("ingest.extract", "permanent")]
    assert (await doc_row(db_exec, doc_id))["status"] == "FAILED"
    r = await client.post(f"{API}/documents/{doc_id}/retry", headers=acct.h)
    assert r.status_code == 409


async def test_duplicate_message_delivery_is_a_no_op(client, admin_engine, db_exec, resources):
    """At-least-once delivery: the same stage message arriving again after
    the document moved on must change nothing."""
    from app.ingestion import pipeline
    from app.workers import tasks

    acct, kb, batch = await _setup(client, "dupe", files=(MD,))
    await drain(admin_engine)
    doc_id = batch["ids"]["expense_policy.md"]
    tenant = (await db_exec("SELECT tenant_id FROM documents WHERE id=:d", d=doc_id))[0][0]
    ctx = pipeline.StageContext(uuid.UUID(doc_id), tenant, 1)
    for stage in ("validate", "chunk", "embed", "index"):
        assert (await tasks._execute_stage(stage, ctx, 0))[0] == "ok"  # skipped by the state machine
    assert (await doc_row(db_exec, doc_id))["status"] == "COMPLETED"
    await _consistent(db_exec, resources, doc_id)
    calls = await db_exec("SELECT count(*) FROM usage_records WHERE document_id=:d", d=doc_id)
    assert calls[0][0] == 1


# ------------------------------------------------------------ upload failures
async def test_upload_failures_are_reported_per_file(client, admin_engine, db_exec):
    acct = await signup(client, "upfail")
    kb = await create_kb(client, acct.h)
    fake_pdf = ("report.pdf", b"%PDF-1.7 pretend" + b"x" * 100, "application/pdf")
    batch = await upload(
        client,
        acct.h,
        kb["id"],
        [MD, HTML, fake_pdf],
        put_override={
            "security.html": SECURITY_HTML.encode() + b"<!-- extra bytes -->",
            "report.pdf": b"this is not a pdf at all" + b"x" * 92,
        },
    )
    done = batch["complete"]
    failed = {f["document_id"]: f["error"] for f in done["failed"]}
    assert batch["ids"]["expense_policy.md"] in done["queued"]
    assert "size" in failed[batch["ids"]["security.html"]]
    assert "signature" in failed[batch["ids"]["report.pdf"]]
    # Failed uploads release their reserved storage quota.
    q = (await client.get(f"{API}/quotas", headers=acct.h)).json()
    assert q["storage_bytes"]["used"] == len(POLICY_MD.encode())


async def test_upload_never_sent_stays_pending_and_can_complete_later(client, admin_engine, db_exec):
    acct = await signup(client, "noupload")
    kb = await create_kb(client, acct.h)
    batch = await upload(client, acct.h, kb["id"], [MD], put=False)
    doc_id = batch["ids"]["expense_policy.md"]
    assert batch["complete"]["not_uploaded"] == [doc_id]
    assert (await doc_row(db_exec, doc_id))["status"] == "PENDING_UPLOAD"
    # The browser retries later with fresh URLs.
    import httpx

    urls = (await client.post(f"{API}/batches/{batch['batch_id']}/upload-urls", headers=acct.h)).json()[
        "items"
    ]
    async with httpx.AsyncClient() as s3:
        await s3.put(urls[0]["upload"]["url"], content=MD[1], headers=urls[0]["upload"]["headers"])
    again = (await client.post(f"{API}/batches/{batch['batch_id']}/complete", headers=acct.h, json={})).json()
    assert again["queued"] == [doc_id]
    await drain(admin_engine)
    assert (await doc_row(db_exec, doc_id))["status"] == "COMPLETED"


async def test_duplicate_file_is_detected(client, admin_engine, db_exec):
    acct, kb, batch = await _setup(client, "dupfile", files=(MD,))
    again = await client.post(
        f"{API}/knowledge-bases/{kb['id']}/batches",
        headers=acct.h,
        json={
            "files": [
                {
                    "filename": "copy.md",
                    "size_bytes": len(MD[1]),
                    "content_type": "text/markdown",
                    "sha256": __import__("hashlib").sha256(MD[1]).hexdigest(),
                }
            ]
        },
    )
    assert again.json()["items"][0]["status"] == "duplicate"


# ------------------------------------------------------------------- delete
async def test_delete_hides_immediately_then_cleans_both_stores(
    client, admin_engine, db_exec, resources, redis_client
):
    acct, kb, batch = await _setup(client, "delete", files=(MD,))
    await drain(admin_engine)
    doc_id = batch["ids"]["expense_policy.md"]
    assert await _search(client, acct.h, "hotel limit", kb["id"])

    await arm(redis_client, "delete.qdrant", "transient", 1)  # first cleanup attempt fails
    assert (await client.delete(f"{API}/documents/{doc_id}", headers=acct.h)).status_code == 204
    # Before any cleanup ran: Qdrant still has points, but search no longer returns them.
    assert await qdrant_count(resources, doc_id) > 0
    assert await _search(client, acct.h, "hotel limit", kb["id"]) == []
    assert (await client.get(f"{API}/documents/{doc_id}", headers=acct.h)).status_code == 404

    log = await drain(admin_engine)
    assert log == [("maintenance.delete_document", "ok", None)]
    assert (await doc_row(db_exec, doc_id))["status"] == "DELETED"
    assert await qdrant_count(resources, doc_id) == 0 and await chunk_rows(db_exec, doc_id) == 0
    assert (
        await resources.storage.ahead(
            f"tenants/{(await db_exec('SELECT tenant_id FROM documents WHERE id=:d', d=doc_id))[0][0]}/documents/{doc_id}/original/expense_policy.md"
        )
    ) is None
    q = (await client.get(f"{API}/quotas", headers=acct.h)).json()
    assert q["storage_bytes"]["used"] == 0


# ------------------------------------------------------------- update/reindex
async def test_reprocess_keeps_old_version_served_until_new_one_is_complete(
    client, admin_engine, db_exec, resources, redis_client
):
    acct, kb, batch = await _setup(client, "reindex", files=(MD,))
    await drain(admin_engine)
    doc_id = batch["ids"]["expense_policy.md"]
    await db_exec(
        "UPDATE knowledge_bases SET chunk_max_tokens=64, chunk_overlap_tokens=8 WHERE id=:k", k=kb["id"]
    )

    await arm(redis_client, "qdrant.upsert", "transient", 50)  # the new version's indexing keeps failing
    r = await client.post(
        f"{API}/documents/{doc_id}/reprocess", headers=acct.h, json={"reason": "smaller chunks"}
    )
    assert r.status_code == 202 and r.json()["version"] == 2
    await drain(admin_engine)
    d = await doc_row(db_exec, doc_id)
    assert d["status"] == "FAILED" and d["current_version"] == 2 and d["indexed_version"] == 1
    hits = await _search(client, acct.h, "hotel limit", kb["id"])
    assert hits, "version 1 must keep answering while version 2 is broken"

    await disarm_all(redis_client)
    assert (await client.post(f"{API}/documents/{doc_id}/retry", headers=acct.h)).status_code == 202
    await drain(admin_engine)
    d = await doc_row(db_exec, doc_id)
    assert d["status"] == "COMPLETED" and d["indexed_version"] == 2
    assert await chunk_rows(db_exec, doc_id, 1) == 0 and await qdrant_count(resources, doc_id, 1) == 0
    await _consistent(db_exec, resources, doc_id)


# ------------------------------------------------------------ reconciliation
async def test_reconciliation_repairs_drift_orphans_and_stuck_documents(
    client, admin_engine, db_exec, resources, redis_client
):
    acct, kb, batch = await _setup(client, "reconcile")
    await drain(admin_engine)
    md_id, html_id = batch["ids"]["expense_policy.md"], batch["ids"]["security.html"]
    tenant = str((await db_exec("SELECT tenant_id FROM documents WHERE id=:d", d=md_id))[0][0])
    await redis_client.delete("reconcile:drift_cursor", "reconcile:orphan_offset")

    # (a) drift: Qdrant lost points of a completed document
    some = (
        await resources.qdrant.scroll(
            resources.store.collection,
            limit=1,
            scroll_filter=models.Filter(
                must=[models.FieldCondition(key="document_id", match=models.MatchValue(value=md_id))]
            ),
        )
    )[0]
    await resources.qdrant.delete(
        resources.store.collection, points_selector=models.PointIdsList(points=[some[0].id]), wait=True
    )
    # (b) orphans: points for a document PostgreSQL never heard of, and a stale version
    ghost = str(uuid.uuid4())
    vec = [1.0] + [0.0] * (resources.store.dims - 1)
    await resources.qdrant.upsert(
        resources.store.collection,
        wait=True,
        points=[
            models.PointStruct(
                id=str(uuid.uuid4()),
                vector={"dense": vec},
                payload={"tenant_id": tenant, "document_id": ghost, "version": 1},
            ),
            models.PointStruct(
                id=str(uuid.uuid4()),
                vector={"dense": vec},
                payload={"tenant_id": tenant, "document_id": html_id, "version": 7},
            ),
        ],
    )
    # (c) stuck: a document whose stage message was lost (e.g. broker data loss)
    await db_exec(
        "UPDATE documents SET status='CHUNKING', updated_at=now() - interval '2 hours' WHERE id=:d", d=html_id
    )

    res = build_resources(redis_client)
    try:
        for _ in range(20):  # rolling cursors: keep running until the sweep wrapped around
            async with task_session() as db:
                report = await run_reconciliation(db, res)
            if not await redis_client.exists("reconcile:orphan_offset"):
                break
    finally:
        await close_resources(res, close_redis=False)
    assert await qdrant_count(resources, ghost) == 0
    assert await qdrant_count(resources, html_id, 7) == 0
    assert report is not None
    await drain(admin_engine)  # re-index (a) and resume (c)
    for doc_id in (md_id, html_id):
        assert (await doc_row(db_exec, doc_id))["status"] == "COMPLETED"
        await _consistent(db_exec, resources, doc_id)


async def test_search_never_crosses_tenants(client, admin_engine):
    a, kb_a, _ = await _setup(client, "tenant-a", files=(MD,))
    b = await signup(client, "tenant-b")
    await drain(admin_engine)
    # B cannot name A's KB...
    r = await client.post(
        f"{API}/search", headers=b.h, json={"query": "hotel limit", "knowledge_base_ids": [kb_a["id"]]}
    )
    assert r.status_code == 404
    # ...and B's unscoped search sees nothing of A's.
    r = await client.post(f"{API}/search", headers=b.h, json={"query": "hotel limit"})
    assert r.status_code == 200 and r.json()["results"] == []
