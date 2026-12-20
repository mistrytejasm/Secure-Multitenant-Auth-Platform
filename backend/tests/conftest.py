"""Test harness: real PostgreSQL (separate ``*_test`` database) + real Redis (DB 15).

The test database is migrated with Alembic and truncated once per session.
Nothing here touches the development database.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _load_base_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        return url
    for env_file in (BACKEND_DIR.parent / ".env", BACKEND_DIR / ".env"):
        if env_file.exists():
            for line in env_file.read_text(encoding="utf-8").splitlines():
                if line.startswith("DATABASE_URL="):
                    base = line.split("=", 1)[1].strip()
                    return re.sub(r"/([^/?]+)(\?|$)", r"/\1_test\2", base, count=1)
    raise RuntimeError("Set TEST_DATABASE_URL or DATABASE_URL in .env")


TEST_DB_URL = _load_base_url()
assert TEST_DB_URL.rsplit("/", 1)[-1].split("?")[0].endswith("_test"), (
    "Refusing to run tests on a non-test DB"
)

os.environ.update(
    {
        "APP_ENV": "test",
        "DEBUG": "false",
        "DATABASE_URL": TEST_DB_URL,
        "REDIS_URL": os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15"),
        "EMAIL_BACKEND": "memory",
        "REFRESH_REUSE_GRACE_SECONDS": "0",
        "JWT_SECRET_KEY": os.environ.get("JWT_SECRET_KEY", "test-secret-key-that-is-long-enough-1234567890"),
        # RAG infrastructure: real services, isolated namespaces (never the dev bucket/collection).
        "S3_BUCKET": "rag-test-documents",
        "QDRANT_COLLECTION_PREFIX": "test_rag_chunks",
        # Deterministic test embedder (clearly separated; refused outside APP_ENV=test).
        # Real-model tests opt in with RAG_REAL_MODELS=1.
        "EMBEDDING_PROVIDER": os.environ.get("TEST_EMBEDDING_PROVIDER", "hash"),
        "RERANKER_PROVIDER": os.environ.get("TEST_RERANKER_PROVIDER", "none"),
        "OTEL_ENABLED": "false",
        "FAULT_INJECTION_ENABLED": "true",  # failure tests arm faults via Redis
        "TASK_MAX_RETRIES": "3",
        "LOG_FORMAT": "text",
    }
)

import httpx  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402


def pytest_sessionstart(session):
    subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        check=True,
        env={**os.environ},
        capture_output=True,
    )


@pytest.fixture(scope="session")
async def admin_engine():
    """Superuser-level engine for fixtures/assertions (bypasses the app role)."""
    engine = create_async_engine(TEST_DB_URL)
    async with engine.begin() as conn:
        tables = (
            await conn.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname='public' "
                    "AND tablename NOT IN ('alembic_version','permissions')"
                )
            )
        ).scalars()
        await conn.execute(text(f"TRUNCATE {', '.join(tables)} RESTART IDENTITY CASCADE"))
    yield engine
    await engine.dispose()


@pytest.fixture(scope="session")
async def redis_client():
    from app.core.redis import create_redis_client

    client = create_redis_client()
    yield client
    await client.aclose()


@pytest.fixture(autouse=True)
async def _clean_state(redis_client, admin_engine):
    from app.services import email_service

    await redis_client.flushdb()
    email_service.outbox.clear()
    yield


@pytest.fixture(scope="session")
async def resources(redis_client):
    """Shared clients (Qdrant, MinIO, embedder, LLM router...). httpx's
    ASGITransport does not run the app lifespan, so tests build them here."""
    from app.core.resources import build_resources, close_resources

    res = build_resources(redis_client)
    await res.store.ensure_collection()
    import asyncio

    await asyncio.to_thread(res.storage.ensure_bucket)
    yield res
    await close_resources(res, close_redis=False)


@pytest.fixture
async def client(redis_client, resources):
    from app.main import app

    app.state.redis = redis_client
    app.state.resources = resources
    transport = httpx.ASGITransport(app=app, client=("203.0.113.10", 50000))
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@pytest.fixture
async def db_exec(admin_engine):
    async def run(sql: str, **params):
        async with admin_engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            return result.fetchall() if result.returns_rows else None

    return run
