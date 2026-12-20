"""Transactional outbox: enqueue background work atomically with DB changes.

The problem it solves ("dual write")::

    UPDATE documents SET status='QUEUED' ...;  COMMIT;   -- succeeds
    rabbitmq.publish(process document)                    -- process crashes here
    => document says QUEUED forever, no worker ever hears about it

or the reverse (publish first, then the commit fails -> a worker processes a
document the DB says doesn't exist).

The fix: write the message into the ``outbox_events`` table **in the same
transaction** as the state change. Either both are committed or neither.
A separate relay process (``app.workers.outbox_relay``) reads pending rows
and publishes them to RabbitMQ, marking each as published. If the relay dies
mid-way, the row is still ``pending`` and is published again later - so
delivery is *at least once*, and consumers are idempotent.

``dedup_key`` is unique: enqueueing the same logical message twice in one
retry storm (e.g. a stage re-run) is a no-op at the database level.
"""

import uuid

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.rag import OutboxEvent


async def enqueue(
    db: AsyncSession,
    *,
    task_name: str,
    payload: dict,
    dedup_key: str,
    tenant_id: uuid.UUID | None,
) -> None:
    """Add a message to the outbox within the caller's transaction (no commit).

    Idempotent per ``dedup_key`` (``ON CONFLICT DO NOTHING``).
    """
    await db.execute(
        insert(OutboxEvent)
        .values(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            task_name=task_name,
            payload=payload,
            dedup_key=dedup_key,
            status="pending",
        )
        .on_conflict_do_nothing(index_elements=["dedup_key"])
    )


def stage_dedup_key(document_id: uuid.UUID, version: int, stage: str, attempt_tag: str = "") -> str:
    """One message per (document, version, stage[, re-run tag])."""
    return f"doc:{document_id}:v{version}:{stage}{(':' + attempt_tag) if attempt_tag else ''}"
