# Failure Handling & PostgreSQL ↔ Qdrant Consistency

> How the platform survives real production failures (uploads that never finish,
> embedding models that crash, Qdrant restarts, workers killed mid-task, lost
> messages) and how PostgreSQL and Qdrant are kept in sync through inserts,
> updates and deletes. Every scenario in this document is covered by an
> automated test that injects the failure into the real pipeline:
> `backend/tests/integration/test_ingestion_failures.py`.

---

## 1. The core problem: two databases, no shared transaction

A document's data lives in several places:

```
                 ┌──────────────────────────┐
                 │ PostgreSQL (source of    │  documents, versions, chunk TEXT,
                 │ truth)                   │  jobs, outbox, usage, quotas
                 └────────────┬─────────────┘
                              │ derived from
        ┌─────────────────────┼──────────────────────┐
        ▼                     ▼                      ▼
 ┌──────────────┐     ┌──────────────┐       ┌──────────────┐
 │ MinIO / S3   │     │ Qdrant       │       │ RabbitMQ     │
 │ original file│     │ vectors +    │       │ work messages│
 │ checkpoints  │     │ filter fields│       │              │
 └──────────────┘     └──────────────┘       └──────────────┘
```

There is no transaction that spans PostgreSQL *and* Qdrant *and* RabbitMQ. If you
write to one and crash before writing to the other, they disagree. You cannot
prevent that; you design so that **every disagreement is either invisible to
users or automatically repaired**.

The rules that make this work:

| Rule | Why |
|---|---|
| **PostgreSQL is the source of truth.** Qdrant is a derived index. | A broken Qdrant can always be rebuilt from PostgreSQL chunk rows + stored embedding checkpoints. The reverse is not true. |
| **Search results are authorized against PostgreSQL**, not trusted from Qdrant. | A point that is in Qdrant but not "served" in PostgreSQL (deleted doc, half-indexed version) is dropped before it reaches the user. |
| **Deterministic IDs**: `chunk_id = uuid5(doc, version, ordinal, content_hash)`. | Re-running any stage writes the *same* IDs → upserts overwrite, never duplicate. |
| **Every stage is idempotent and may run more than once.** | Message delivery is at-least-once; retries and redeliveries are normal. |
| **State changes + "what to do next" commit together** (transactional outbox). | A crash can never leave "DB updated but no message" or "message but no DB row". |
| **A served version pointer** (`documents.indexed_version`). | Re-indexing builds the new version beside the old one and flips the pointer only when the new one is complete (blue/green per document). |
| **Reconciliation** runs every 2 minutes. | Anything the above missed (lost messages, failed cleanups, drift) is detected and repaired. |

---

## 2. The layers of defence

```
 failure ─► (1) retry inside the call  ─► (2) Celery task retry ─► (3) FAILED + DLQ
            httpx/Ollama/Qdrant calls      backoff + jitter,        message kept in
            retry_async: 4 tries,          TASK_MAX_RETRIES (5)     <queue>.dlq,
            honours Retry-After            per stage                document FAILED,
                                                                    visible in the UI
                                                                         │
                     (5) reconciliation (every 2 min) ◄── (4) operator / user
                     stuck docs, lost messages,          POST /documents/{id}/retry
                     Qdrant drift, orphan points,        python -m app.workers.dlq replay
                     abandoned uploads, stuck deletes
```

1. **Call-level retry** (`app/core/retry.py`): transient network errors, 429 and
   5xx responses are retried up to 4 times with exponential backoff and full
   jitter (`random(0, min(20s, 0.5 × 2^n))`). `Retry-After` is honoured.
2. **Task-level retry** (`app/workers/tasks.py`): if the whole stage still
   fails, Celery retries the task after `random(1, min(300s, 5 × 2^n))` seconds,
   up to `TASK_MAX_RETRIES`. Each attempt is recorded in `ingestion_jobs`
   (`status=retrying`, `attempts`, `error`).
3. **Dead letter**: permanent errors (corrupt file, wrong type, duplicate,
   quota) are not retried at all; exhausted retries and poison messages end
   the same way: document `FAILED` with an `error_code`, and the message is
   rejected without requeue, so RabbitMQ moves it to `<queue>.dlq`.
4. **Human/automatic re-drive**: `POST /documents/{id}/retry` (UI button) or
   `python -m app.workers.dlq replay ingest.embed.dlq` resumes the document **at
   the failed stage**, reusing checkpoints.
5. **Reconciliation** (`app/workers/reconciliation.py`) catches what nobody
   reported: see §6.

Why the random **jitter**? If Ollama restarts and 500 tasks fail at the same
moment, retrying them all exactly 10 s later just crashes it again (a
"thundering herd"). Random delays spread the retries out.

Why **permanent vs transient**? Retrying a corrupt PDF five times wastes 5×
the CPU and delays the error the user needs to see. Only failures that might
succeed later are retried.

---

## 3. Why each stage can safely run twice

```
           ┌──────── begin_stage ────────┐
 message ─►│ UPDATE documents             │ 0 rows? → duplicate / stale / deleted
           │   SET status = 'EMBEDDING'   │          → skip, ack, done
           │ WHERE id = :id               │
           │   AND current_version = :v   │
           │   AND deleted_at IS NULL     │
           │   AND status IN ('CHUNKING', │  ← may come from the previous stage
           │                 'EMBEDDING') │  ← or re-enter the same one (= retry)
           └──────────────┬───────────────┘
                          ▼
                 do the work idempotently
                 (same input → same IDs, upserts)
                          ▼
           ┌──────── finish_stage (ONE transaction) ───────┐
           │ ingestion_jobs.status = 'succeeded'            │
           │ INSERT outbox_events (next stage)              │
           │   ON CONFLICT (dedup_key) DO NOTHING           │
           └────────────────────────────────────────────────┘
```

* A **duplicate delivery** of a stage message after the document moved on
  matches 0 rows and is skipped (test: `test_duplicate_message_delivery_is_a_no_op`).
* A message for an **old version** (the document was re-processed) or a
  **deleted** document is skipped the same way.
* **Next-stage dedup key** = `doc:{id}:v{version}:{next_stage}:after:{triggering message id}`.
  The triggering message ID is the outbox event ID (which is also the Celery
  task ID and stays the same across Celery retries and redeliveries). So a
  duplicate delivery produces the *same* key, and the second insert is
  ignored, while a deliberate re-run (retry button, reconciliation) comes with
  a new message ID and gets a new key.
  *Found by the reconciliation test:* with a key of only
  `doc:{id}:v1:index`, a resumed document's follow-up message collided with
  the key from its first run and was silently dropped, stranding the
  document. Real bug, fixed.

---

## 4. Failure scenarios, one by one

### 4.1 Upload failures (browser → MinIO)

```
 Browser ──1. register batch──► API  (validates names/sizes/types, reserves storage quota,
                                      creates PENDING_UPLOAD rows, returns presigned PUT URLs)
 Browser ──2. PUT file─────────► MinIO (direct; the API never sees the bytes)
 Browser ──3. complete─────────► API  (HEAD each object: exists? size == declared?
                                      first 8 KB: magic bytes match the type?)
```

| What goes wrong | What happens | Test |
|---|---|---|
| Network drops during the PUT | S3 PUT is atomic: the object either fully exists or doesn't. Complete reports it as `not_uploaded`; the document stays `PENDING_UPLOAD`. The browser gets fresh URLs (`POST /batches/{id}/upload-urls`) and retries. | `test_upload_never_sent_stays_pending_and_can_complete_later` |
| User closes the tab and never comes back | Reconciliation marks `PENDING_UPLOAD` rows older than 24 h as `FAILED (upload_expired)` and **releases the reserved storage quota**. | reconciliation §6 |
| Uploaded file is bigger/smaller than registered | `FAILED (size_mismatch)`, quota released. Prevents "register 1 KB, upload 5 GB". | `test_upload_failures_are_reported_per_file` |
| File named `.pdf` but isn't a PDF | Magic-byte check → `FAILED (bad_content)`. Checked again by the worker (`validate` stage) with the full SHA-256. | same |
| Same request sent twice (double click, client retry after timeout) | `Idempotency-Key` header: the second request returns the stored response, nothing is registered twice. | live E2E run |
| Same file uploaded twice | SHA-256 duplicate detection, per knowledge base, at registration and again in the worker (unique partial index). | `test_duplicate_file_is_detected` |
| One bad file in a 2,000-file batch | Rejections are **per file**; the other 1,999 proceed. | `test_upload_failures_are_reported_per_file` |

### 4.2 Embedding fails (Ollama down, OOM, timeout)

```
 chunk rows committed in PostgreSQL ✔
 embed stage:  reserve token quota ─► call model ✘
                                       │
                 quota reservation released (no charge for failed work)
                 job → retrying, Celery retries with backoff
                                       │
                 attempt 3: model back ─► vectors saved to MinIO checkpoint
                                          (embeddings.npz) ─► usage recorded once
```

* PostgreSQL already has the chunk **text**; Qdrant has nothing yet; the
  document is `EMBEDDING` and **not searchable**, which is correct, because a
  chunk without a vector can't be found consistently.
* Tokens are charged only for the successful call
  (test asserts `tenant quota used == sum(usage_records)`).
* If the model stays down past the retry budget → `FAILED (retries_exhausted)`,
  message in `ingest.embed.dlq`. When the model is back: retry button / DLQ replay.

Test: `test_embedding_failure_is_retried_then_succeeds`.

### 4.3 PostgreSQL has the data but Qdrant write fails

"Data ingested in PostgreSQL, embedding done, but storing in Qdrant failed":

```
 PostgreSQL: chunks v1 ✔   MinIO: embeddings.npz ✔   Qdrant: ✘ (down)
 documents.indexed_version = NULL  → nothing served, nothing half-visible
```

* Index stage retries (each retry re-uses the **embeddings checkpoint**: no
  second model call, no second token charge).
* Retries exhausted → `FAILED`. Later `POST /documents/{id}/retry` resumes at
  `index` only. The test asserts the embedding usage count is still **1**.
* After the upsert, the stage **counts** the points in Qdrant for this
  document version and requires `count == chunk rows` before marking the
  document `COMPLETED`.

Test: `test_qdrant_down_exhausts_retries_then_retry_resumes_without_reembedding`.

### 4.4 Crash *between* the Qdrant write and the PostgreSQL commit

The most dangerous window:

```
 index stage:  upsert points ✔ ──► [CRASH] ──► UPDATE documents SET COMPLETED,
                                               indexed_version = 1   (never ran)
```

* Qdrant now has points that PostgreSQL doesn't consider served.
* **Users don't see them**: retrieval authorizes every candidate against
  `documents.indexed_version = chunk.version`, which is still NULL.
* **The retry doesn't duplicate them**: deterministic chunk IDs → upsert
  overwrites the same points.
* If the version is abandoned instead, the **orphan sweep** deletes the points (§6).

Test: `test_crash_between_qdrant_write_and_postgres_commit`.

### 4.5 Worker killed mid-task (OOM, deploy, power loss)

* `task_acks_late=True`: the message is acknowledged only after the task
  finishes, so a killed worker's message is redelivered by RabbitMQ.
* `task_reject_on_worker_lost=True`: a crashed child process requeues the message.
* **Poison messages** (a file that crashes the parser *every* time would loop
  forever, because no Python code survives to count retries): `begin_stage`
  increments `ingestion_jobs.attempts` *before* working; when a redelivered
  message sees `attempts > TASK_MAX_RETRIES + 2` the document is failed as
  `poison_message` and the message dead-lettered.
* `worker_max_tasks_per_child=200` recycles processes to contain parser memory leaks.
* Celery soft/hard time limits (30/35 min) stop pathological documents
  (Linux prefork workers; the Windows threads pool used for local dev cannot
  enforce them).

### 4.6 Message lost (broker data loss, relay bug, manual purge)

The document sits in, say, `CHUNKING` and nothing will ever wake it.
Reconciliation finds documents in a processing state with no update for
`STAGE_STUCK_AFTER_SECONDS` (15 min) **and no pending outbox event**, looks at
`ingestion_jobs` to see whether the current stage already succeeded, and
re-queues the right stage. Observed for real in development: a worker bug
(event-loop sharing in the Windows threads pool) stranded three documents in
`QUEUED`. One was recovered when RabbitMQ redelivered its unacknowledged
message to the restarted worker (`acks_late`); the reconciliation run at
22:40 reported `{'requeued': 2}` and the other two then completed. No manual
action.

### 4.7 RabbitMQ down while the API is accepting uploads

The API never talks to RabbitMQ: it writes to the outbox table. Uploads keep
working; the relay publishes the backlog when RabbitMQ returns (publisher
confirms → a row is marked `published` only after RabbitMQ stored it). Failed
publishes back off per row (`available_at`).

### 4.8 Queue overload (2,000-file batches)

The relay stops admitting *new* documents (`ingest.validate`) while ingestion
queues hold more than `QUEUE_BACKPRESSURE_MAX_DEPTH` messages, but keeps
relaying later stages, so in-flight work drains first. Queue depth is exported
as the `rag.queue.depth` metric.

---

## 5. Update and delete in both stores

### 5.1 Update = new version, blue/green per document

```
 v1 served (indexed_version = 1)       reprocess → current_version = 2
 ┌───────────────────────────┐        ┌──────────────────────────────┐
 │ PG chunks v1 │ Qdrant v1  │  ───►  │ PG chunks v1+v2│ Qdrant v1+v2│  v2 being built,
 └───────────────────────────┘        └──────────────────────────────┘  v1 still answers
                                                     │ v2 index verified (counts match)
                                                     ▼
                                       UPDATE documents SET indexed_version = 2   ← the flip
                                                     ▼
                                       delete Qdrant points ≠ v2, PG chunk rows ≠ v2
                                       (best-effort; reconciliation repeats it)
```

* No moment where the document has no searchable data, and no moment where
  search mixes v1 and v2 chunks (authorization filters on `indexed_version`).
* If v2 fails, v1 keeps serving (test: `test_reprocess_keeps_old_version_served_until_new_one_is_complete`).
* Changing the **embedding model** uses a different Qdrant collection
  (`rag_chunks_<model>_<dims>`), so old and new vectors never mix.

### 5.2 Delete = hide now, clean up asynchronously

```
 DELETE /documents/{id}
   └─ ONE transaction: deleted_at = now(), status = DELETING,
                       storage quota released, outbox "maintenance.delete_document"
   └─ from this commit on, search excludes the document (authorization checks deleted_at)

 maintenance.delete_document (retried ×10, then reconciliation re-queues it)
   1. Qdrant: delete points by filter (tenant_id + document_id)      idempotent
   2. MinIO: delete tenants/{t}/documents/{id}/ (original + checkpoints) idempotent
   3. PostgreSQL: delete chunk rows, status = DELETED                 idempotent
```

The document row itself is kept (status `DELETED`) as an audit record and for
usage history. Test: `test_delete_hides_immediately_then_cleans_both_stores`
injects a Qdrant failure into the first cleanup attempt and asserts that the
document was invisible before cleanup ran, and that afterwards Qdrant points,
chunk rows, MinIO objects and storage quota are all gone.

---

## 6. Reconciliation: the safety net

Runs every 2 minutes (`maintenance.reconcile`, Celery beat). Each check is
bounded, so a run is always cheap; rolling cursors in Redis cover the whole
data set over successive runs.

| Check | Detects | Repair |
|---|---|---|
| Stuck stages | processing state, no update for 15 min, no pending outbox event | re-queue the current (or next) stage |
| Abandoned uploads | `PENDING_UPLOAD` > 24 h | `FAILED (upload_expired)`, release storage quota |
| Unfinished deletes | `DELETING` > 10 min | re-queue cleanup |
| **Index drift** (recent docs every run + rolling cursor over all) | Qdrant point count of the served version ≠ PostgreSQL chunk rows of that version | re-run `index` from the embeddings checkpoint (no model cost) |
| Stale chunk rows | PG chunk rows of versions neither served nor in progress | delete them |
| **Orphan points** (rolling Qdrant scroll) | points whose document doesn't exist / is deleted, or whose version is neither served nor in progress | delete them |

Test: `test_reconciliation_repairs_drift_orphans_and_stuck_documents` deletes
a point behind the system's back, inserts points for a non-existent document
and a stale version, and strands a document in `CHUNKING`; one reconciliation
pass (plus processing the re-queued work) restores the invariant for every
document:

```
chunk rows (served version) == Qdrant points (served version) == chunk_count
and no Qdrant points for any other version
```

---

## 7. Operating it

```bash
# See failures
GET  /api/v1/knowledge-bases/{kb}/documents?status=FAILED
GET  /api/v1/documents/{id}/jobs            # per-stage attempts, durations, errors

# Retry one document (UI button), resumes at the failed stage
POST /api/v1/documents/{id}/retry           # 409 for non-retryable (bad file) errors

# Dead-letter queues
python -m app.workers.dlq stats
python -m app.workers.dlq peek ingest.index.dlq 5
python -m app.workers.dlq replay ingest.index.dlq
python -m app.workers.dlq purge ingest.extract.dlq        # after review only

# Failure drills (dev/staging only; refused when APP_ENV=production)
FAULT_INJECTION_ENABLED=true
python -m app.core.faults arm embed.call transient 3
python -m app.core.faults arm qdrant.upsert transient 100
python -m app.core.faults clear
```

**Live drill (real relay → RabbitMQ → Celery → DLQ, 2026-12-19, `TASK_MAX_RETRIES=2`):**

```
armed qdrant.upsert (Qdrant "down"), uploaded parking.md
22:47:18  ingest.index retry: Retry in 1.8s
22:47:20  ingest.index retry: Retry in 3.7s
22:47:25  ingest.index reject requeue=False: retries_exhausted
          document FAILED (retries_exhausted); search returns nothing for it
          ingest.index.dlq = 1  (x-death: queue=ingest.index, reason=rejected)
disarmed; python -m app.workers.dlq replay ingest.index.dlq
          95fd439e-…  requeued at index
22:47:39  ingest.index succeeded → COMPLETED 2 s after replay
          embedding calls for the document: 1 (checkpoint reused), all DLQs empty
```

Fault points: `stage.<validate|extract|chunk|embed|index>`, `embed.call`,
`qdrant.upsert`, `index.after_upsert`, `delete.qdrant`.

Metrics to alert on (OpenTelemetry → SigNoz): `rag.stage.failures` by
`kind` (transient/permanent/exhausted/poison), `rag.queue.depth` for `*.dlq` > 0,
`rag.documents.completed{result=failed}` rate, `rag.outbox.published` stalling
while pending rows grow.

---

## 8. Real bugs these failure tests and live runs found

| Bug | Symptom | Fix |
|---|---|---|
| Next-stage dedup key reused across re-runs | A document resumed by reconciliation/retry stopped at `EMBEDDING` forever: its follow-up `index` message collided with the first run's key and `ON CONFLICT DO NOTHING` dropped it | Key derived from the triggering message ID (§3) |
| Module-level SQLAlchemy engine shared between task event loops | "Lock … bound to a different event loop"; three documents stranded in `QUEUED` | One short-lived NullPool engine per task invocation (`task_session()`) |
| `langdetect` not thread-safe | Under concurrency, 399 of 400 detections wrong (Chinese → none, English → `af`); a Chinese document was stored with no language | Process-wide lock around detection (`tests/unit/test_language.py`) |
| Reconciliation query used `~text(...)` | Every reconciliation run crashed, so lost messages were never recovered | `NOT EXISTS` in SQL |
| MuPDF not thread-safe (documented upstream) | Risk under the Windows threads pool | `PDF_LOCK` (uncontended under Linux prefork) |

## 9. Known limits (honest list)

* **Qdrant IDF across tenants**: the sparse (BM25) IDF statistic is computed
  over the whole shared collection, so one tenant's term frequencies slightly
  influence another tenant's sparse *scores* (never which documents can be
  seen: tenant filtering is enforced on every query). Per-tenant collections
  remove this, at the cost of many collections.
* **Time limits on Windows**: the threads pool used for local development
  can't kill a hung task; production workers run Linux prefork, where
  time limits apply.
* **Reconciliation delay**: lost-message recovery waits up to
  `STAGE_STUCK_AFTER_SECONDS` (15 min) + one run (2 min). Lower it for faster
  recovery at the cost of more false positives on very slow documents.
