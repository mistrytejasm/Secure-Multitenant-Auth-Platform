"""OpenTelemetry setup shared by every process (API, workers, outbox relay).

What it does
------------
* Creates a ``TracerProvider``, ``MeterProvider`` and ``LoggerProvider`` that
  export over OTLP/gRPC to ``OTEL_EXPORTER_OTLP_ENDPOINT`` (the SigNoz
  OpenTelemetry collector in our compose stack).
* Auto-instruments FastAPI, SQLAlchemy, Redis, httpx and Celery so every
  request/task produces a trace with DB, cache and HTTP child spans.
* Bridges Python ``logging`` into OTel logs, so logs are searchable in SigNoz
  next to the trace that produced them.

When ``OTEL_ENABLED`` is false the global no-op providers stay in place: every
``tracer.start_as_current_span`` / ``counter.add`` call is still valid but does
nothing, so application code never needs ``if telemetry_enabled`` checks.

Idempotent: calling :func:`setup_telemetry` twice in one process is a no-op.
"""

import logging

from app.core.config import settings

logger = logging.getLogger(__name__)
_initialised = False


def setup_telemetry(service_name: str | None = None) -> bool:
    """Configure OpenTelemetry providers and exporters for this process.

    Args:
        service_name: overrides ``OTEL_SERVICE_NAME`` (workers pass ``rag-worker``).

    Returns:
        True when exporters were installed, False when telemetry is disabled.

    Side effects: installs global providers and a logging handler. Performs no
    network I/O itself; exporters send data from background threads.
    """
    global _initialised
    if _initialised or not settings.OTEL_ENABLED:
        return _initialised

    from opentelemetry import metrics, trace
    from opentelemetry._logs import set_logger_provider
    from opentelemetry.exporter.otlp.proto.grpc._log_exporter import OTLPLogExporter
    from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
    from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    endpoint = settings.OTEL_EXPORTER_OTLP_ENDPOINT
    insecure = endpoint.startswith("http://")
    resource = Resource.create(
        {
            "service.name": service_name or settings.OTEL_SERVICE_NAME,
            "service.version": "2.0.0",
            "deployment.environment": settings.OTEL_DEPLOYMENT_ENVIRONMENT,
        }
    )

    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, insecure=insecure))
    )
    trace.set_tracer_provider(tracer_provider)

    reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=endpoint, insecure=insecure), export_interval_millis=15000
    )
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader]))

    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(
        BatchLogRecordProcessor(OTLPLogExporter(endpoint=endpoint, insecure=insecure))
    )
    set_logger_provider(logger_provider)
    logging.getLogger().addHandler(LoggingHandler(level=logging.INFO, logger_provider=logger_provider))

    _instrument_libraries()
    _initialised = True
    logger.info("OpenTelemetry enabled", extra={"otlp_endpoint": endpoint})
    return True


def _instrument_libraries() -> None:
    """Enable auto-instrumentation for the libraries we use (best effort)."""
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.instrumentation.redis import RedisInstrumentor

    HTTPXClientInstrumentor().instrument()
    RedisInstrumentor().instrument()
    try:
        from opentelemetry.instrumentation.celery import CeleryInstrumentor

        CeleryInstrumentor().instrument()
    except Exception as exc:  # pragma: no cover - optional
        logger.warning("Celery instrumentation unavailable: %s", type(exc).__name__)


def instrument_fastapi(app) -> None:
    """Attach FastAPI request tracing (excludes health checks to cut noise)."""
    if not settings.OTEL_ENABLED:
        return
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(app, excluded_urls="health,ready,metrics")


def instrument_sqlalchemy(engine) -> None:
    """Trace SQL statements of an async engine (statement text, never parameters)."""
    if not settings.OTEL_ENABLED:
        return
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

    SQLAlchemyInstrumentor().instrument(engine=engine.sync_engine, enable_commenter=False)


def shutdown_telemetry() -> None:
    """Flush and stop exporters (called on graceful shutdown)."""
    if not _initialised:
        return
    from opentelemetry import metrics, trace
    from opentelemetry._logs import get_logger_provider

    for provider in (trace.get_tracer_provider(), metrics.get_meter_provider(), get_logger_provider()):
        shutdown = getattr(provider, "shutdown", None)
        if shutdown:
            try:
                shutdown()
            except Exception:  # noqa: S110  # nosec B110 - best effort at exit
                pass
