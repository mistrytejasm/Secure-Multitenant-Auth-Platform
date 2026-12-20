"""Liveness and readiness probes.

* ``/health`` (alias ``/health/live``) - the process is up. No dependency
  checks: a liveness probe that fails because the DB is down would make
  Kubernetes restart healthy API pods in a loop.
* ``/ready`` (alias ``/health/ready``) - can this instance serve traffic?
  **Required** dependencies: PostgreSQL, Redis, Qdrant, object storage,
  RabbitMQ. Any of them down -> 503 so the load balancer stops routing here.
  **Optional** model services (Ollama, reranker, Groq) are reported but don't
  fail readiness: the LLM has a fallback and retrieval works without the
  reranker, so taking the API out of rotation would be worse.

Each check has a 2-second timeout so a hung dependency can't hang the probe.
"""

import asyncio
import logging
from urllib.parse import urlparse

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import settings
from app.db.session import engine

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Health"])
CHECK_TIMEOUT = 2.0


@router.get("/health")
@router.get("/health/live")
async def liveness():
    """Process is up (no dependency checks)."""
    return {"status": "ok"}


async def _db() -> None:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))


async def _broker() -> None:
    url = urlparse(settings.CELERY_BROKER_URL)
    _, writer = await asyncio.open_connection(url.hostname or "localhost", url.port or 5672)
    writer.close()
    await writer.wait_closed()


async def _check(name: str, coro, results: dict) -> None:
    try:
        await asyncio.wait_for(coro, CHECK_TIMEOUT)
        results[name] = True
    except Exception as exc:
        logger.warning("readiness check failed", extra={"dependency": name, "error": type(exc).__name__})
        results[name] = False


@router.get("/ready")
@router.get("/health/ready")
async def readiness(request: Request):
    """Ready to serve traffic: every required dependency reachable."""
    res = getattr(request.app.state, "resources", None)
    redis = getattr(request.app.state, "redis", None)
    required: dict[str, bool] = {}
    optional: dict[str, bool] = {}
    checks = [_check("database", _db(), required)]
    checks.append(_check("redis", redis.ping() if redis else asyncio.sleep(-1, result=None), required))
    if res is not None:
        checks += [
            _check("qdrant", res.qdrant.get_collections(), required),
            _check("object_storage", res.storage.aping(), required),
            _check("broker", _broker(), required),
            _check("ollama", res.http.get(f"{settings.OLLAMA_BASE_URL}/api/version", timeout=CHECK_TIMEOUT), optional),
        ]
        if res.reranker is not None:
            checks.append(_check("reranker", res.reranker.ping(), optional))
    await asyncio.gather(*checks)
    if redis is None:
        required["redis"] = False
    ready = all(required.values())
    return JSONResponse(
        status_code=200 if ready else 503,
        content={
            "status": "ready" if ready else "not_ready",
            "checks": required,
            "optional": optional,
            "llm_providers": [p.name for p in res.llm.providers] if res else [],
        },
    )
