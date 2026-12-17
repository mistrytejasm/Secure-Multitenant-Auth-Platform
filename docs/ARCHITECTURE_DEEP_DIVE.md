# Architecture Deep Dive

Companion to Chapters [2](COMPLETE_PROJECT_LEARNING_GUIDE.md#chapter-2--system-architecture),
[4](COMPLETE_PROJECT_LEARNING_GUIDE.md#chapter-4--project-structure) and
[5](COMPLETE_PROJECT_LEARNING_GUIDE.md#chapter-5--fastapi-fundamentals-with-real-code) of the learning guide.
Everything here is derived from the code; file links point to the source.

---

## 1. System context

```
            ┌────────────┐        ┌────────────┐
            │  End user  │        │ CI / script│
            │  (browser) │        │ (API key)  │
            └─────┬──────┘        └─────┬──────┘
                  │ HTTPS (prod)        │ X-API-Key
                  ▼                     ▼
        ┌───────────────────────────────────────────┐
        │  Reverse proxy (Nginx in Docker / Vite dev)│  same origin: SPA + /api
        └────────────────────┬──────────────────────┘
                             ▼
        ┌───────────────────────────────────────────┐
        │  FastAPI application (stateless processes) │
        └──────┬──────────────────┬─────────────┬────┘
               ▼                  ▼             ▼
         PostgreSQL 17        Redis 7.4     SMTP (Mailpit in dev)
         source of truth      ephemeral     transactional email
         + RLS                state
```

Stateful components are **only** Postgres (durable) and Redis (ephemeral). API processes keep no
per-user state, so they scale horizontally.

---

## 2. Backend layers and their contracts

| Layer | Package | May import | Must not | Contract |
|---|---|---|---|---|
| Entry | [app/main.py](../backend/app/main.py) | everything | — | Builds the app: lifespan, middleware, routers, handlers |
| Middleware | [app/middleware](../backend/app/middleware) | core | services, models | Cross-cutting HTTP concerns |
| API | [app/api](../backend/app/api) | services, schemas, core, db, models | — | HTTP in/out, dependencies, cookies, status codes |
| Services | [app/services](../backend/app/services) | models, core, db, other services | `Request`, `Response` (except `RequestMeta.from_request`) | Business rules; raise `DomainError`; usually don't commit |
| Schemas | [app/schemas](../backend/app/schemas) | pydantic | models, services | Request/response shapes, validation |
| Models | [app/models](../backend/app/models) | sqlalchemy | services, api | Tables |
| Core | [app/core](../backend/app/core) | config | api, services | Config, security primitives, Redis helpers, errors, logging |
| DB | [app/db](../backend/app/db) | core | api, services | Engine, sessions, RLS context |

**Commit ownership.** Most services flush and leave `commit()` to the endpoint, which first adds an
audit event so the change and its audit row commit atomically (e.g. [roles.py](../backend/app/api/v1/endpoints/roles.py)).
Auth flows in `auth_service` commit inside the service, because they must persist failure records
(login attempts, family revocation) before raising.

---

## 3. Request lifecycle in detail

```
 1. Uvicorn accepts the connection; with --proxy-headers it rewrites client IP/scheme from trusted proxies
 2. RequestContextMiddleware      (added last → runs first)
      - X-Request-ID: reuse if it matches ^[A-Za-z0-9._-]{1,64}$, else uuid4
      - request_id_ctx ContextVar set → every log line in this request carries it
 3. TrustedHostMiddleware         - Host not in TRUSTED_HOSTS → 400
 4. CORSMiddleware                - preflight / origin check against CORS_ORIGINS
 5. Router match → FastAPI dependency resolution (each dependency once per request):
      get_db → AsyncSession(RLSSession) — fail-closed RLS context
      bearer_scheme / X-API-Key header
      get_auth_context → set_tenant_context → permissions
      require_permission(...)
 6. Body validation (Pydantic StrictModel, extra="forbid") → 422 on error
 7. Endpoint → service(s) → flush → audit → commit
 8. Response model validation/serialisation (response_model, exclude_none where set)
 9. Exception handlers: DomainError → {"detail"}; any other Exception → 500 {"detail","request_id"}
10. RequestContextMiddleware adds headers: X-Request-ID, nosniff, X-Frame-Options DENY,
    Referrer-Policy, Permissions-Policy, COOP; /api/*: Cache-Control no-store + CSP default-src 'none';
    HSTS if COOKIE_SECURE
11. The response is sent; BackgroundTasks (emails) run after it. The DB session is closed by get_db's
    `async with` when FastAPI exits the request's yield-dependencies (email tasks don't use it)
```

---

## 4. Transaction and session model

- One `AsyncSession` per request ([db/session.py](../backend/app/db/session.py)), created by `AsyncSessionLocal` with:
  - `sync_session_class=RLSSession`: carries the RLS context in `session.info`;
  - `expire_on_commit=False`: objects stay readable after commit (no lazy loads in async);
  - `autoflush=False`: explicit `flush()` calls control when SQL is sent.
- Several commits can happen in one request. Each new transaction triggers `after_begin`, which
  re-applies `app.current_tenant_id` / `app.rls_bypass` from `session.info`.
- `set_tenant_context` / `set_system_context` update `session.info` **and**, if a transaction is
  already open, apply the change immediately (`_apply_now`).

---

## 5. Error model

| Exception | HTTP | Raised by |
|---|---|---|
| `DomainError` | 400 (or a custom code) | services: validation of business rules |
| `AuthenticationError` | 401 | services: bad credentials or tokens |
| `PermissionDeniedError` | 403 | services: escalation, wrong invitee, own membership |
| `NotFoundError` | 404 | services: object not in the caller's tenant |
| `ConflictError` | 409 | services: duplicates, last-Admin, role in use |
| `HTTPException` | any | dependencies and endpoints (401 with `WWW-Authenticate`, 403, 429, 503) |
| Pydantic validation | 422 | FastAPI |
| anything else | 500 | generic handler; stack trace logged, never returned |

Source: [core/exceptions.py](../backend/app/core/exceptions.py).

---

## 6. Configuration

[core/config.py](../backend/app/core/config.py) uses `pydantic-settings`:

- Sources: environment variables, then `<repo>/.env`, then `backend/.env` (case-sensitive; unknown keys ignored).
- Required with no default: `DATABASE_URL`, `REDIS_URL`, `JWT_SECRET_KEY`.
- `APP_ENV=production` triggers `_validate_production`: JWT secret ≥ 32 characters,
  `MFA_ENCRYPTION_KEY` set, `COOKIE_SECURE=true`, and no `*` in CORS. Otherwise the app refuses to start.
- `settings` is a module-level singleton imported where needed.

---

## 7. Redis usage map

| Concern | Module | Keys | Failure in production / dev |
|---|---|---|---|
| Rate limits | [core/rate_limit.py](../backend/app/core/rate_limit.py) | `rl:*` | 503 / skip |
| Access-token revocation | [core/token_store.py](../backend/app/core/token_store.py) | `revoked:jti:*`, `revoked:user:*` | 503 / skip |
| One-time markers | same | `mfa:used:*`, `mfa:challenge:*` | 503 / allow |

One client per process, created in `lifespan` ([core/redis.py](../backend/app/core/redis.py): `decode_responses=True`, 5 s timeouts).

---

## 8. Email delivery

[services/email_service.py](../backend/app/services/email_service.py):

- Backends: `smtp` (via `asyncio.to_thread(smtplib…)`), `console` (logs without the link), `memory` (tests).
- Triggered with FastAPI `BackgroundTasks` **after** the response is sent.
- Delivery errors are logged (exception class name only) and swallowed, so a request never fails because of SMTP.
- ⚠️ No retries, no queue, no outbox table. If the process stops before the task runs, the email is lost.

---

## 9. Design decisions (ADR-style)

| # | Decision | Alternatives | Why this one | Consequence |
|---|---|---|---|---|
| 1 | Layered monolith | Microservices | One security boundary, simpler testing | Scale by replicas, not by service |
| 2 | JWT access + opaque refresh | Server sessions only; JWT refresh | Cheap verification + revocable long-lived credential | Needs Redis for instant access revocation |
| 3 | Re-read permissions per request | Permissions in the JWT | Instant role changes and suspensions | ~3–4 small queries per request |
| 4 | Refresh in an HttpOnly cookie for browsers, body for API clients | Always the body | XSS can't steal the 7-day credential; CLIs still work | CSRF protection needed (double-submit) |
| 5 | Same-origin proxy | CORS with credentials | SameSite=Strict works; less CORS risk | Requires a proxy in each environment |
| 6 | Forced RLS + transaction-local context | App filters only; schema per tenant; DB per tenant | A defence-in-depth backstop at low operational cost | Bypass call sites must be reviewed |
| 7 | Shared schema with a `tenant_id` column | Schema/DB per tenant | Simple migrations, cheap tenants | Isolation relies on RLS + filters |
| 8 | Fixed-window rate limits | Sliding window, token bucket | Simple, atomic | Bursts at window edges |
| 9 | Fail closed in production | Fail open | Security over availability | Redis outage = partial outage |
| 10 | Email in BackgroundTasks | Celery/RQ | No extra infrastructure | No retries or durability |

---

## 10. Frontend architecture (summary)

See [FRONTEND_ARCHITECTURE.md](FRONTEND_ARCHITECTURE.md). In short: React 19 + Vite; TanStack Query
for server state; an `AuthProvider` context for the session; an axios client with the token in
memory, the CSRF header and single-flight refresh; route guards and `<Can>` for permission-aware UI.

---

## 11. Known architectural limits

- CPU-bound Argon2 on the event loop.
- No caching of permissions or user lookups (deliberate, for correctness).
- No metrics or tracing; logs are plain text with request IDs.
- Single-region; no read replicas; no multi-key JWT support.
- These are listed with suggested fixes in [Chapter 22](COMPLETE_PROJECT_LEARNING_GUIDE.md#chapter-22--security-best-practices-implemented-vs-recommended).
