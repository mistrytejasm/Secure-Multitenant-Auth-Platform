"""Outbox relay: publishes ``outbox_events`` rows to RabbitMQ.

Loop::

    BEGIN
    SELECT ... FROM outbox_events
     WHERE status = 'pending' AND available_at <= now()
     ORDER BY created_at LIMIT :n
     FOR UPDATE SKIP LOCKED          -- several relays can run side by side
    publish each (publisher confirms: RabbitMQ has stored it)
    UPDATE ... SET status = 'published'
    COMMIT

``SKIP LOCKED`` lets multiple relay replicas share the table without
blocking each other or publishing the same row concurrently. If a relay
crashes after publishing but before COMMIT, the rows stay ``pending`` and are
published again: at-least-once, which the idempotent consumers absorb. The
Celery task ID is derived from the outbox row ID, so a duplicate publish is
also recognisable in logs and traces.

Back-pressure: when the ingestion queues already hold more than
``QUEUE_BACKPRESSURE_MAX_DEPTH`` messages, the relay stops admitting *new*
documents (``ingest.validate``) but keeps relaying later stages, so work in
flight drains first and memory/queues stay bounded even for a 2,000-file batch.

Also exports RabbitMQ queue depths as an OpenTelemetry gauge.
"""

import asyncio
import logging
import signal
import time
from datetime import UTC, datetime, timedelta

import httpx
from opentelemetry.metrics import CallbackOptions, Observation
from sqlalchemy import text

from app.core.config import settings
from app.core.logging import setup_logging
from app.core.metrics import meter, outbox_published
from app.core.telemetry import setup_telemetry, shutdown_telemetry
from app.db.session import make_engine, make_session_factory, set_system_context
from app.workers.celery_app import QUEUE_NAMES, celery_app, declare_topology

logger = logging.getLogger("app.outbox_relay")
_depths: dict[str, int] = {}


def fetch_queue_depths() -> dict[str, int]:
    """Messages ready+unacked per queue from the RabbitMQ management API."""
    r = httpx.get(
        f"{settings.RABBITMQ_MANAGEMENT_URL}/api/queues/%2F",
        auth=(settings.RABBITMQ_MANAGEMENT_USER, settings.RABBITMQ_MANAGEMENT_PASSWORD),
        timeout=3.0,
    )
    r.raise_for_status()
    return {q["name"]: int(q.get("messages", 0)) for q in r.json()}


def _observe_depths(_: CallbackOptions):
    for name, depth in _depths.items():
        yield Observation(depth, {"queue": name})


meter.create_observable_gauge(
    "rag.queue.depth", callbacks=[_observe_depths], description="RabbitMQ queue depth"
)


class Relay:
    def __init__(self) -> None:
        self.engine = make_engine(pooled=True)
        self.Session = make_session_factory(self.engine)
        self.stopping = False
        self._last_depth_check = 0.0
        self.backpressure = False

    def _refresh_depths(self) -> None:
        if time.monotonic() - self._last_depth_check < 5:
            return
        self._last_depth_check = time.monotonic()
        try:
            _depths.clear()
            _depths.update(fetch_queue_depths())
        except Exception as exc:
            logger.warning("Queue depth check failed", extra={"error": type(exc).__name__})
            return
        ingest_depth = sum(
            d for q, d in _depths.items() if q.startswith("ingest.") and not q.endswith(".dlq")
        )
        was = self.backpressure
        self.backpressure = ingest_depth > settings.QUEUE_BACKPRESSURE_MAX_DEPTH
        if self.backpressure != was:
            logger.warning(
                "Back-pressure %s", "ON" if self.backpressure else "OFF", extra={"ingest_depth": ingest_depth}
            )

    async def relay_once(self) -> int:
        """Publish one batch. Returns the number of events published."""
        await asyncio.to_thread(self._refresh_depths)
        exclude = "AND task_name <> 'ingest.validate'" if self.backpressure else ""
        async with self.Session() as db:
            await set_system_context(db)
            rows = (
                await db.execute(
                    text(
                        "SELECT id, task_name, payload, attempts, created_at FROM outbox_events "
                        f"WHERE status = 'pending' AND available_at <= now() {exclude} "  # noqa: S608  # nosec B608 - constant fragment
                        "ORDER BY created_at LIMIT :n FOR UPDATE SKIP LOCKED"
                    ),
                    {"n": settings.OUTBOX_BATCH_SIZE},
                )
            ).all()
            published = 0
            for event_id, task_name, payload, attempts, created_at in rows:
                try:
                    await asyncio.to_thread(
                        celery_app.send_task,
                        task_name,
                        kwargs={**payload, "enqueued_at": created_at.isoformat()},
                        task_id=str(event_id),
                    )
                except Exception as exc:
                    delay = min(300, 2 ** min(attempts, 8))
                    await db.execute(
                        text(
                            "UPDATE outbox_events SET attempts = attempts + 1, last_error = :e, "
                            "available_at = :at WHERE id = :id"
                        ),
                        {
                            "e": f"{type(exc).__name__}: {exc}"[:500],
                            "at": datetime.now(UTC) + timedelta(seconds=delay),
                            "id": event_id,
                        },
                    )
                    logger.warning(
                        "Publish failed",
                        extra={"task": task_name, "error": type(exc).__name__, "retry_in_s": delay},
                    )
                    continue
                await db.execute(
                    text(
                        "UPDATE outbox_events SET status = 'published', published_at = now(), attempts = attempts + 1 WHERE id = :id"
                    ),
                    {"id": event_id},
                )
                published += 1
                outbox_published.add(1, {"task": task_name})
            await db.commit()
            return published

    async def purge_old(self) -> None:
        """Published rows older than 7 days are only history; delete them in small batches."""
        async with self.Session() as db:
            await set_system_context(db)
            await db.execute(
                text(
                    "DELETE FROM outbox_events WHERE id IN (SELECT id FROM outbox_events WHERE status = 'published' "
                    "AND published_at < now() - interval '7 days' LIMIT 1000)"
                )
            )
            await db.commit()

    async def run(self) -> None:
        await asyncio.to_thread(declare_topology)
        logger.info("Outbox relay started")
        last_purge = 0.0
        while not self.stopping:
            try:
                n = await self.relay_once()
                if time.monotonic() - last_purge > 3600:
                    await self.purge_old()
                    last_purge = time.monotonic()
            except Exception as exc:
                logger.error("Relay iteration failed", extra={"error": type(exc).__name__})
                n = 0
            if n < settings.OUTBOX_BATCH_SIZE:
                await asyncio.sleep(settings.OUTBOX_POLL_INTERVAL_SECONDS)
        await self.engine.dispose()
        logger.info("Outbox relay stopped")


def main() -> None:
    setup_logging(False, settings.LOG_FORMAT, settings.LOG_LEVEL)
    setup_telemetry("rag-outbox-relay")
    relay = Relay()

    def stop(*_):
        relay.stopping = True  # finish the current batch, then exit (graceful)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        asyncio.run(relay.run())
    finally:
        shutdown_telemetry()


_ = QUEUE_NAMES

if __name__ == "__main__":
    main()
