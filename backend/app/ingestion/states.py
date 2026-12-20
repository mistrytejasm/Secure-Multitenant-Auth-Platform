"""Document lifecycle states and atomic transitions.

::

    PENDING_UPLOAD --(upload complete + verified)--> QUEUED
    QUEUED -> VALIDATING -> EXTRACTING -> CHUNKING -> EMBEDDING -> INDEXING -> COMPLETED
    any processing state --(permanent error / retries exhausted)--> FAILED
    FAILED / COMPLETED --(reprocess)--> QUEUED (new version)
    any --(delete)--> DELETING --(cleanup done)--> DELETED

Atomic transitions: a stage moves a document forward with a *conditional*
update::

    UPDATE documents SET status = 'EXTRACTING'
     WHERE id = :id AND status IN ('VALIDATING', 'EXTRACTING') AND current_version = :v

If a duplicate message arrives after the document already moved on (or was
deleted), zero rows match and the worker skips the stage. Re-entering the
*same* stage is allowed, which is what lets a crashed stage be retried.
"""

PENDING_UPLOAD = "PENDING_UPLOAD"
QUEUED = "QUEUED"
VALIDATING = "VALIDATING"
EXTRACTING = "EXTRACTING"
CHUNKING = "CHUNKING"
EMBEDDING = "EMBEDDING"
INDEXING = "INDEXING"
COMPLETED = "COMPLETED"
FAILED = "FAILED"
DELETING = "DELETING"
DELETED = "DELETED"

PIPELINE = [VALIDATING, EXTRACTING, CHUNKING, EMBEDDING, INDEXING]
PROCESSING = frozenset({QUEUED, *PIPELINE})
TERMINAL = frozenset({COMPLETED, FAILED, DELETED})

# stage name -> (status it sets, statuses it may start from)
STAGE_ENTRY = {
    "validate": (VALIDATING, {QUEUED, VALIDATING}),
    "extract": (EXTRACTING, {VALIDATING, EXTRACTING}),
    "chunk": (CHUNKING, {EXTRACTING, CHUNKING}),
    "embed": (EMBEDDING, {CHUNKING, EMBEDDING}),
    "index": (INDEXING, {EMBEDDING, INDEXING}),
}
NEXT_STAGE = {"validate": "extract", "extract": "chunk", "chunk": "embed", "embed": "index", "index": None}

# stage -> Celery task name (routing to queues happens in celery_app)
TASK_FOR_STAGE = {
    "validate": "ingest.validate",
    "extract": "ingest.extract",
    "chunk": "ingest.chunk",
    "embed": "ingest.embed",
    "index": "ingest.index",
}
