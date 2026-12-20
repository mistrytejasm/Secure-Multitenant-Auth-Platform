"""Celery application: queues, routing, reliability settings, beat schedule.

RabbitMQ vs Celery: **RabbitMQ** is the message broker - it stores messages
durably in queues and delivers them. **Celery** is the Python task framework
on top - it serializes a function call into a message, routes it to a queue,
and runs it in a worker process.

Queues (one per stage so each can be scaled and monitored on its own)::

    ingest.validate  ingest.extract  ingest.ocr  ingest.chunk
    ingest.embed     ingest.index    maintenance

Reliability settings and why:

* ``task_acks_late=True`` - the message is acknowledged only *after* the task
  finishes. If the worker crashes mid-task, RabbitMQ redelivers it.
  (Default early-ack would lose the work.) This gives **at-least-once**
  delivery, so every task is written to be idempotent.
* ``task_reject_on_worker_lost=True`` - if the worker process is killed
  (OOM, SIGKILL), the message is requeued instead of acknowledged.
* ``worker_prefetch_multiplier=1`` - each worker process reserves one message
  at a time. Long tasks + high prefetch = messages stuck behind a busy worker
  while others sit idle; prefetch 1 spreads work fairly and bounds memory.
* ``confirm_publish`` - the relay waits for RabbitMQ to confirm it stored the
  message before marking the outbox row published.
* Time limits - soft limit raises inside the task (clean failure + retry),
  hard limit kills a stuck process (e.g. a pathological PDF).
* Dead letters - every queue has ``x-dead-letter-exchange=rag.dlx``. A task
  that fails permanently is rejected without requeue and RabbitMQ moves the
  message to ``<queue>.dlq`` for inspection/replay.
"""

from celery import Celery
from celery.signals import worker_process_init, worker_ready
from kombu import Exchange, Queue

from app.core.config import settings

MAIN_EXCHANGE = Exchange("rag", type="direct", durable=True)
DLX = Exchange("rag.dlx", type="direct", durable=True)

QUEUE_NAMES = [
    "ingest.validate",
    "ingest.extract",
    "ingest.ocr",
    "ingest.chunk",
    "ingest.embed",
    "ingest.index",
    "maintenance",
]


def _queue(name: str) -> Queue:
    return Queue(
        name,
        MAIN_EXCHANGE,
        routing_key=name,
        durable=True,
        queue_arguments={"x-dead-letter-exchange": DLX.name, "x-dead-letter-routing-key": f"{name}.dlq"},
    )


def dead_letter_queues() -> list[Queue]:
    return [Queue(f"{n}.dlq", DLX, routing_key=f"{n}.dlq", durable=True) for n in QUEUE_NAMES]


celery_app = Celery("rag", broker=settings.CELERY_BROKER_URL, include=["app.workers.tasks"])
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_backend=None,  # status lives in PostgreSQL, not in a Celery result store
    task_ignore_result=True,
    task_queues=[_queue(n) for n in QUEUE_NAMES],
    task_default_queue="maintenance",
    task_default_exchange=MAIN_EXCHANGE.name,
    task_routes={
        "ingest.validate": {"queue": "ingest.validate", "routing_key": "ingest.validate"},
        "ingest.extract": {"queue": "ingest.extract", "routing_key": "ingest.extract"},
        "ingest.extract_ocr": {"queue": "ingest.ocr", "routing_key": "ingest.ocr"},
        "ingest.chunk": {"queue": "ingest.chunk", "routing_key": "ingest.chunk"},
        "ingest.embed": {"queue": "ingest.embed", "routing_key": "ingest.embed"},
        "ingest.index": {"queue": "ingest.index", "routing_key": "ingest.index"},
        "maintenance.*": {"queue": "maintenance", "routing_key": "maintenance"},
    },
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_soft_time_limit=1800,
    task_time_limit=2100,
    worker_max_tasks_per_child=200,  # recycle processes to bound memory growth from parsers
    broker_connection_retry_on_startup=True,
    broker_transport_options={"confirm_publish": True},
    worker_cancel_long_running_tasks_on_connection_loss=True,
    beat_schedule={
        "reconcile": {"task": "maintenance.reconcile", "schedule": 120.0},
    },
    timezone="UTC",
)


def declare_topology() -> None:
    """Declare exchanges, work queues and dead-letter queues (idempotent).

    Workers declare the queues they consume automatically, but nobody consumes
    the DLQs, so they must be declared explicitly or dead letters are dropped.
    """
    with celery_app.connection_for_write() as conn:
        channel = conn.default_channel
        for q in [_queue(n) for n in QUEUE_NAMES] + dead_letter_queues():
            q.bind(channel).declare()


@worker_ready.connect
def _on_worker_ready(**_):  # pragma: no cover - runtime hook
    declare_topology()


@worker_process_init.connect
def _on_process_init(**_):  # pragma: no cover - runtime hook
    """Per worker *process*: logging + telemetry (exporter threads don't survive fork)."""
    from app.core.logging import setup_logging
    from app.core.telemetry import setup_telemetry

    setup_logging(False, settings.LOG_FORMAT, settings.LOG_LEVEL)
    setup_telemetry(settings.OTEL_SERVICE_NAME if settings.OTEL_SERVICE_NAME != "rag-api" else "rag-worker")
