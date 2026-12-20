"""FastAPI application factory and lifespan.

Startup (lifespan "before yield"):
  1. telemetry (OpenTelemetry providers + library instrumentation)
  2. shared clients (Redis, httpx, Qdrant, S3) via ``build_resources``
  3. best-effort bootstrap: S3 bucket + CORS, Qdrant collection + indexes.
     Failures are logged, not fatal - ``/ready`` reports the dependency as
     down until it recovers, so an orchestrator won't route traffic yet.

Shutdown (after yield): close HTTP/Qdrant/Redis pools, dispose the database
engine (returns every pooled connection), flush telemetry exporters.
Uvicorn stops accepting new connections and waits for in-flight requests
before running this, which is what makes the shutdown graceful.
"""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.health import router as health_router
from app.api.v1.router import api_router
from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import setup_logging
from app.core.resources import build_resources, close_resources
from app.core.telemetry import instrument_fastapi, instrument_sqlalchemy, setup_telemetry, shutdown_telemetry
from app.db.session import engine
from app.middleware.request_context import RequestContextMiddleware

setup_logging(settings.DEBUG, settings.LOG_FORMAT, settings.LOG_LEVEL)
setup_telemetry(settings.OTEL_SERVICE_NAME)
instrument_sqlalchemy(engine)
logger = logging.getLogger(__name__)


async def _bootstrap(app: FastAPI) -> None:
    res = app.state.resources
    try:
        await asyncio.to_thread(res.storage.ensure_bucket)
    except Exception as exc:
        logger.warning("Object storage bootstrap failed", extra={"error": type(exc).__name__})
    try:
        await res.store.ensure_collection()
    except Exception as exc:
        logger.warning("Qdrant bootstrap failed", extra={"error": type(exc).__name__})


@asynccontextmanager
async def lifespan(app: FastAPI):
    res = build_resources()
    app.state.resources = res
    app.state.redis = res.redis  # used by the existing auth code
    await _bootstrap(app)
    logger.info("API started", extra={"env": settings.APP_ENV})
    try:
        yield
    finally:
        await close_resources(app.state.resources)
        await engine.dispose()
        shutdown_telemetry()
        logger.info("API stopped")


def create_app() -> FastAPI:
    app = FastAPI(
        title="Multi-Tenant RAG Platform",
        description="Enterprise multi-tenant RAG platform built on a tenant-aware auth & RBAC core",
        version="2.0.0",
        debug=settings.DEBUG,
        lifespan=lifespan,
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None if settings.is_production else "/redoc",
        openapi_url=None if settings.is_production else "/openapi.json",
    )
    register_exception_handlers(app)

    # Order: last added runs first.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,  # never "*" with credentials
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Request-ID",
            "X-API-Key",
            "X-CSRF-Token",
            "X-Token-Transport",
            "Idempotency-Key",
        ],
        expose_headers=["X-Request-ID", "Retry-After", "X-RateLimit-Limit", "X-RateLimit-Remaining"],
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_hosts_list)
    app.add_middleware(RequestContextMiddleware)

    app.include_router(health_router)
    app.include_router(api_router, prefix="/api/v1")
    instrument_fastapi(app)
    return app


app = create_app()
