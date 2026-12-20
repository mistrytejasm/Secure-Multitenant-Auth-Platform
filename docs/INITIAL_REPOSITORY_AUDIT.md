# Initial Repository Audit

Date: 2026-12-19 · Branch: `dev` · Baseline commit: `40e0526`

## 1. What already existed

The repository was a working **multi-tenant authentication and authorization platform**
(FastAPI + PostgreSQL + Redis + React). No RAG code existed.

Baseline test run before any change: **61 passed, 0 failed** (`pytest -q`, 81 s, real
PostgreSQL `*_test` database + Redis DB 15).

| Concern | Where | Reused? |
|---|---|---|
| JWT access tokens (HS256, `sub`, `tid`, `jti`, `iss`, `aud`) | `backend/app/core/security.py` | Yes, unchanged |
| Refresh-token rotation, reuse detection, HttpOnly cookie | `services/auth_service.py`, `api/cookies.py` | Yes, unchanged |
| Access-token revocation list | `core/token_store.py` (Redis) | Yes |
| MFA (TOTP + recovery codes) | `services/mfa_service.py` | Yes |
| API keys (tenant scoped, hashed) | `services/api_key_service.py` | Yes |
| Current user dependency | `api/deps.py::get_current_user` | Yes |
| Tenant resolution + membership validation | `api/deps.py::get_auth_context` — tenant comes from the signed JWT `tid`, then the membership/role is **re-read from PostgreSQL** | Yes — this is the integration point |
| RBAC | `require_permission(...)`, `services/rbac_service.py` (permission catalog, Admin/Member system roles, escalation guards) | Yes — extended with RAG permissions |
| Row-Level Security | `db/session.py` (`set_tenant_context`, `set_system_context`), migration `b8d4f0e3c5a2` | Yes — RLS policies added to every new tenant table |
| Redis | `core/redis.py` | Yes |
| Rate limiting | `core/rate_limit.py` — fixed window `INCR`+`EXPIRE` (two calls, not atomic) | Kept for auth endpoints; new atomic Lua limiter added for RAG |
| Request ID + security headers | `middleware/request_context.py` | Yes |
| Logging | `core/logging.py` — plain text | Replaced with JSON + trace correlation (same `request_id` contextvar) |
| Error handling | `core/exceptions.py` — `{"detail": ...}` | Extended to a standard envelope that stays backward compatible |
| Health | `/health`, `/health/live`, `/health/ready` | Extended (`/ready` alias, more dependencies) |
| Frontend | React 19 + Vite 8 + TanStack Query + axios + custom CSS component kit (`components/ui`) | Yes — RAG pages added with the same kit |
| Migrations | 6 Alembic revisions, head `b8d4f0e3c5a2` | New revisions appended only (non-destructive) |
| Docker | Compose with postgres/redis/mailpit + `app` profile | Extended |

## 2. Integration contract with the auth platform

The auth platform lives **in this repository**, so no external adapter is needed. The RAG
code obtains identity only through `AuthContext` (from `require_permission`):

```
AuthContext.user.id        -> authenticated user ID
AuthContext.tenant.id      -> active tenant ID (from signed JWT, verified against an
                              active membership row in PostgreSQL)
AuthContext.membership     -> membership row (status = active)
AuthContext.role           -> role
AuthContext.permissions    -> effective permission codes (from the DB, not the JWT)
```

A tenant ID supplied by the client (body, query, header) is **never** used for
authorization. The JWT `tid` is signed, and the membership is re-checked on every request.

## 3. Gaps found

1. Existing fixed-window limiter uses two non-atomic Redis calls; no token bucket, no
   per-tenant/per-user policies, no quotas, no concurrency limits.
2. No standard error envelope (only `detail`).
3. Logs are not JSON and carry no trace IDs; no metrics or tracing.
4. No object storage, message broker, vector DB or workers.
5. Frontend has no RAG features.

## 4. Environment facts that shape the design

* Ollama on the host with `qwen3-embedding:0.6b` (1024-dim, multilingual, 32k context),
  `qwen3.5:4b` and `qwen3.5:2b`.
* GPU: RTX 2050 with 4 GB VRAM → the 4B LLM and the reranker cannot share it, so the
  reranker runs on CPU in its own service.
* 16 GB RAM → SigNoz (ClickHouse) is run as an optional compose stack.
* The development database holds existing user data → only additive migrations; tests use
  the separate `*_test` database.
