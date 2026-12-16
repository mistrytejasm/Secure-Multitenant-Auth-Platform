import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.db.session import engine

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Health"])


@router.get("/health")
@router.get("/health/live")
async def liveness():
    """Process is up (no dependency checks)."""
    return {"status": "ok"}


@router.get("/health/ready")
async def readiness(request: Request):
    """Ready to serve traffic: PostgreSQL and Redis reachable."""
    checks = {"database": False, "redis": False}
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["database"] = True
    except Exception as exc:
        logger.warning("readiness: database check failed: %s", type(exc).__name__)
    try:
        await request.app.state.redis.ping()
        checks["redis"] = True
    except Exception as exc:
        logger.warning("readiness: redis check failed: %s", type(exc).__name__)
    ready = all(checks.values())
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ready" if ready else "not_ready", "checks": checks},
    )
