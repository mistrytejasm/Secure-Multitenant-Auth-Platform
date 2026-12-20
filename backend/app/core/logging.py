"""Structured logging.

Every log line carries the request ID (from :data:`request_id_ctx`) and, when
OpenTelemetry is active, the current ``trace_id``/``span_id`` so a log line in
SigNoz can be clicked through to the trace that produced it.

Two formats are supported (``LOG_FORMAT``):

* ``json`` (default) - one JSON object per line, for machines.
* ``text`` - human-friendly, for local debugging.

Security: never pass raw document text, prompts or secrets as log arguments.
Use IDs and counts instead. ``LOG_SENSITIVE_CONTENT`` gates the few places
that may log content for debugging.
"""

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")

# Attributes every LogRecord has; anything else was passed through ``extra=``.
_STANDARD_ATTRS = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {
    "message",
    "asctime",
    "request_id",
    "trace_id",
    "span_id",
}


def _current_trace_ids() -> tuple[str, str]:
    """Return ``(trace_id, span_id)`` of the active span, or ``("-", "-")``.

    Imported lazily so logging works even when OpenTelemetry is not installed.
    """
    try:
        from opentelemetry import trace

        ctx = trace.get_current_span().get_span_context()
        if ctx and ctx.is_valid:
            return format(ctx.trace_id, "032x"), format(ctx.span_id, "016x")
    except Exception:  # noqa: S110  # nosec B110 - logging must never fail
        pass
    return "-", "-"


class ContextFilter(logging.Filter):
    """Attach request and trace correlation IDs to every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_ctx.get()
        record.trace_id, record.span_id = _current_trace_ids()
        return True


# Backwards-compatible name used by older code/tests.
RequestIdFilter = ContextFilter


class JsonFormatter(logging.Formatter):
    """Render a record as a single-line JSON object."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", "-"),
            "trace_id": getattr(record, "trace_id", "-"),
            "span_id": getattr(record, "span_id", "-"),
        }
        for key, value in record.__dict__.items():
            if key not in _STANDARD_ATTRS and not key.startswith("_"):
                payload[key] = value if isinstance(value, (str, int, float, bool, type(None))) else str(value)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def setup_logging(debug: bool = False, fmt: str = "json", level: str | None = None) -> None:
    """Configure the root logger once per process.

    Args:
        debug: force DEBUG level.
        fmt: ``"json"`` or ``"text"``.
        level: explicit level name (overridden by ``debug``).
    """
    resolved = logging.DEBUG if debug else getattr(logging, (level or "INFO").upper(), logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(ContextFilter())
    if fmt == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s | %(levelname)s | req=%(request_id)s trace=%(trace_id)s | %(name)s | %(message)s"
            )
        )
    root = logging.getLogger()
    root.setLevel(resolved)
    # Keep any OpenTelemetry log handler that telemetry.setup attached.
    root.handlers = [h for h in root.handlers if h.__class__.__name__ == "LoggingHandler"] + [handler]
    # Noisy third-party loggers.
    for noisy in ("httpx", "httpcore", "botocore", "urllib3", "pika", "amqp", "kombu"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
