# The Complete Project Learning Guide

### Secure Multi-Tenant Authentication & Authorization Platform: from zero to interview-ready

> **Who this is for:** someone who knows basic Python and basic JavaScript, has heard words like
> "JWT" and "RBAC", and wants to *really* understand how a production-style authentication system
> works, well enough to rebuild it and explain it in an interview.
>
> **Ground rule of this guide:** everything here is taken from the code in this repository.
> Code blocks are copied from real files, and each one links to its source. When something is
> **not implemented**, the guide says so in a box like this:
>
> > ⚠️ **NOT IMPLEMENTED:** …
>
> Line numbers in links were correct when the guide was written. If the code changes, the
> function names still let you find the right place.

---

## How to read this guide

1. **Read Parts 1 and 2 first.** They give you the mental model: what the system is, how the
   pieces connect and how a request flows through FastAPI.
2. **Part 3 is the core.** Every authentication feature is taught with the same 13-step format:

   | Step | Section | What you get |
   |---|---|---|
   | A | What is it? | A plain-English definition |
   | B | Why do we need it? | The problem it solves |
   | C | Core concept | The idea behind it, without code |
   | D | How it works here | The flow in this project |
   | E | Diagram | ASCII flow or sequence diagram |
   | F | Actual code | Real code from the repo, with a source link |
   | G | Line by line | What each important line does |
   | H | Practical example | Concrete values going through the flow |
   | I | Behind the scenes | What happens in the DB, Redis and the browser |
   | J | Common mistakes | What beginners (and seniors) get wrong |
   | K | Security notes | Threats and how they are handled |
   | L | Interview answer | A short spoken answer you can memorise |
   | M | Key takeaways | 3–5 bullets |

3. **Parts 4 and 5** cover authorization, multi-tenancy, API keys and rate limiting.
4. **Parts 6 and 7** cover the React frontend, Docker, testing and operations.
5. **Parts 8 and 9** prepare you for interviews.

Supporting deep dives (each one is self-contained):

| Document | Read it when you want… |
|---|---|
| [ARCHITECTURE_DEEP_DIVE.md](ARCHITECTURE_DEEP_DIVE.md) | Layers, request lifecycle, middleware order, design decisions |
| [DATABASE_SCHEMA_EXPLAINED.md](DATABASE_SCHEMA_EXPLAINED.md) | Every table, column, constraint and migration |
| [AUTHENTICATION_FLOW.md](AUTHENTICATION_FLOW.md) | All auth sequence diagrams in one place |
| [AUTHORIZATION_AND_RBAC.md](AUTHORIZATION_AND_RBAC.md) | Permission catalogue, endpoint → permission map, escalation guards |
| [MULTI_TENANT_SECURITY.md](MULTI_TENANT_SECURITY.md) | Row-Level Security, tenant context, BOLA/IDOR |
| [FRONTEND_ARCHITECTURE.md](FRONTEND_ARCHITECTURE.md) | React structure, API client, routing and guards |
| [TESTING_AND_DEPLOYMENT.md](TESTING_AND_DEPLOYMENT.md) | Test suites, Docker, CI-style checks, production checklist |
| [INTERVIEW_PREPARATION.md](INTERVIEW_PREPARATION.md) | Pitches, STAR stories, drills |
| [GLOSSARY.md](GLOSSARY.md) | Every term in one alphabetical list |

Existing reference docs: [API.md](API.md), [ARCHITECTURE.md](ARCHITECTURE.md),
[SECURITY.md](SECURITY.md), [TESTING.md](TESTING.md), [FINAL_REPORT.md](FINAL_REPORT.md).

---

## Table of contents

**Part 1: Big picture**
1. [What are we building?](#chapter-1--what-are-we-building)
2. [System architecture](#chapter-2--system-architecture)
3. [Technology stack and alternatives](#chapter-3--technology-stack-and-alternatives)

**Part 2: Foundations**
4. [Project structure](#chapter-4--project-structure)
5. [FastAPI fundamentals with real code](#chapter-5--fastapi-fundamentals-with-real-code)
6. [Database design and migrations](#chapter-6--database-design-and-migrations)

**Part 3: Authentication**
7. [User registration](#chapter-7--user-registration)
8. [Email verification](#chapter-8--email-verification)
9. [Login](#chapter-9--login)
10. [JWT access tokens](#chapter-10--jwt-access-tokens)
11. [Refresh tokens and rotation](#chapter-11--refresh-tokens-and-rotation)
12. [Logout and session management](#chapter-12--logout-and-session-management)
13. [Password reset and password change](#chapter-13--password-reset-and-password-change)
14. [Multi-factor authentication (TOTP)](#chapter-14--multi-factor-authentication-totp)
15. [OAuth / OpenID Connect (not implemented)](#chapter-15--oauth--openid-connect-not-implemented)

**Part 4: Authorization and multi-tenancy**
16. [Authentication vs authorization](#chapter-16--authentication-vs-authorization)
17. [Role-Based Access Control (RBAC)](#chapter-17--role-based-access-control-rbac)
18. [FastAPI authorization dependencies](#chapter-18--fastapi-authorization-dependencies)
19. [Multi-tenant isolation](#chapter-19--multi-tenant-isolation)

**Part 5: Machine access and protection**
20. [API keys](#chapter-20--api-keys)
21. [Redis and rate limiting](#chapter-21--redis-and-rate-limiting)
22. [Security best practices: implemented vs recommended](#chapter-22--security-best-practices-implemented-vs-recommended)

**Part 6: Frontend**
23. [Frontend architecture](#chapter-23--frontend-architecture)
24. [Login and registration UI](#chapter-24--login-and-registration-ui)
25. [Authentication state on the client](#chapter-25--authentication-state-on-the-client)
26. [Dashboard and role-based UI](#chapter-26--dashboard-and-role-based-ui)

**Part 7: Running it for real**
27. [Docker](#chapter-27--docker)
28. [Testing strategy](#chapter-28--testing-strategy)
29. [The full end-to-end journey (15 steps)](#chapter-29--the-full-end-to-end-journey-15-steps)
30. [Production operations](#chapter-30--production-operations)

**Part 8: Interview preparation**
31. [Explaining the project (2 / 5 / 10 minutes)](#chapter-31--explaining-the-project-2--5--10-minutes)
32. [Interview questions and answers (100+)](#chapter-32--interview-questions-and-answers-100)

**Part 9: Reference**
33. [Glossary](#chapter-33--glossary)
34. [Common mistakes](#chapter-34--common-mistakes)
35. [Cheat sheet](#chapter-35--cheat-sheet)

---
---

# PART 1: BIG PICTURE

---

## Chapter 1 — What are we building?

### A. What is it?

A **multi-tenant SaaS identity platform**: the login, organisation and permission system that
sits underneath any business app such as a CRM, a project tracker or an HR tool.

- **Multi-tenant** means many companies ("tenants", "organisations") share one deployment and one
  database, and must never see each other's data.
- **Authentication** answers *"who are you?"* (passwords, MFA, tokens).
- **Authorization** answers *"what are you allowed to do here?"* (roles and permissions per tenant).

### B. Why do we need it?

Every SaaS product needs this, and it is where the worst bugs happen:

| Failure | Real consequence |
|---|---|
| Passwords stored badly | One DB leak exposes every user's password |
| Long-lived tokens | A stolen token works for weeks |
| Missing tenant filter in one query | Company A reads Company B's data (a data breach) |
| Client-side-only permission checks | Anyone with `curl` becomes an admin |
| No rate limiting | Password guessing at thousands of attempts per second |

### C. Core concept: the three questions on every request

```
 1. WHO is calling?               -> authentication (access token or API key)
 2. In WHICH organisation?        -> tenant context  (tid claim → membership row)
 3. Are they ALLOWED to do this?  -> authorization   (role → permissions in the DB)
```

### D. What the project actually does (feature inventory)

✅ = implemented and covered by tests · ⚠️ = partial or limited · ❌ = not implemented

| Area | Feature | Status | Where |
|---|---|---|---|
| Registration | Sign-up creates organisation + Admin membership + system roles atomically | ✅ | [auth_service.register_user](../backend/app/services/auth_service.py#L149) |
| Registration | No account enumeration (duplicate email → same 202 response) | ✅ | same |
| Email | Verification link (single-use, 30 min), resend, invalidates old links | ✅ | [auth_service.verify_email](../backend/app/services/auth_service.py#L198) |
| Login | Argon2id passwords, generic errors, timing equalisation | ✅ | [auth_service.login](../backend/app/services/auth_service.py#L243) |
| Login | Multi-organisation selection, tenant switching | ✅ | same, [switch_tenant](../backend/app/services/auth_service.py#L340) |
| Tokens | 15-min JWT access token, opaque refresh token (7 days) | ✅ | [security.py](../backend/app/core/security.py) |
| Tokens | Refresh rotation, reuse detection, family revocation, 5 s grace | ✅ | [refresh_session](../backend/app/services/auth_service.py#L352) |
| Tokens | Immediate access-token revocation via Redis denylist | ✅ | [token_store.py](../backend/app/core/token_store.py) |
| Browser | HttpOnly SameSite=Strict refresh cookie + double-submit CSRF | ✅ | [cookies.py](../backend/app/api/cookies.py) |
| Sessions | List / revoke one / sign out everywhere | ✅ | [auth endpoints](../backend/app/api/v1/endpoints/auth.py#L208) |
| Passwords | Forgot/reset (15 min, single-use), change (re-issues session) | ✅ | [auth_service](../backend/app/services/auth_service.py#L494) |
| MFA | TOTP enrolment with QR, 8 recovery codes, replay protection, disable | ✅ | [mfa_service.py](../backend/app/services/mfa_service.py) |
| RBAC | 17-permission catalogue, Admin/Member system roles, custom roles | ✅ | [rbac_service.py](../backend/app/services/rbac_service.py) |
| RBAC | Anti-escalation (can't grant what you don't hold, can't edit own role) | ✅ | [validate_grant](../backend/app/services/rbac_service.py#L82) |
| Members | Invite by email, accept, change role/status, remove, last-Admin guard | ✅ | [membership_service.py](../backend/app/services/membership_service.py) |
| Isolation | PostgreSQL Row-Level Security (FORCE) on 5 tenant tables | ✅ | [RLS migration](../backend/alembic/versions/b8d4f0e3c5a2_row_level_security.py) |
| Machine access | Tenant API keys (`ak_live_…`), scoped, hashed, revocable | ✅ | [api_key_service.py](../backend/app/services/api_key_service.py) |
| Abuse | Redis fixed-window rate limits on auth endpoints | ✅ | [rate_limit.py](../backend/app/core/rate_limit.py) |
| Audit | Security audit log with per-tenant viewer | ✅ | [audit_service.py](../backend/app/services/audit_service.py) |
| Frontend | React SPA: auth pages, dashboard, members, roles, API keys, audit, security | ✅ | [frontend/src](../frontend/src) |
| Ops | Docker images, compose stack, health/readiness probes | ✅ | [docker-compose.yml](../docker-compose.yml) |
| SSO | OAuth 2.0 / OpenID Connect social login | ❌ | see [Chapter 15](#chapter-15--oauth--openid-connect-not-implemented) |
| Account | Change email address, delete account | ❌ | not in the code |
| Users | Endpoints using `users:create/update/delete` permissions | ❌ | permissions exist in the catalogue, but no endpoint checks them |
| Jobs | Durable background job queue (retries for email) | ❌ | email uses FastAPI `BackgroundTasks` (in-process, no retry) |
| Billing, quotas, SAML, SCIM | — | ❌ | out of scope |

### E. Diagram: the product from a user's point of view

```
  Alice (founder)                         Bob (employee)
       │ registers "Acme"                      │ receives invite email
       ▼                                       ▼
  ┌───────────────────────── Tenant "Acme" ──────────────────────────┐
  │  Roles: Admin (17 perms) · Member (4 perms) · Support (custom)   │
  │  Memberships: Alice→Admin   Bob→Support                          │
  │  API keys: "CI bot" (users:read)                                 │
  │  Audit log: auth.registered, membership.invited, …               │
  └──────────────────────────────────────────────────────────────────┘
  ┌───────────────────────── Tenant "Globex" ────────────────────────┐
  │  Completely invisible to Acme users: enforced in SQL by RLS      │
  └──────────────────────────────────────────────────────────────────┘
```

### F–I. Code, line-by-line, example and behind the scenes

This chapter is an overview, so the code comes in later chapters. The best single file to open
first is [backend/app/api/deps.py](../backend/app/api/deps.py). Its docstring sums up the whole
authorization model in four lines:

```python
"""Authentication & authorization dependencies.

Every tenant-scoped endpoint depends on :func:`require_permission`, which:

1. authenticates the caller (Bearer access token **or** ``X-API-Key``),
2. re-reads the *current* user / tenant / membership / role from the database
   (JWT role claims are never trusted for authorization),
3. pins the DB session to the caller's tenant (PostgreSQL RLS context),
4. checks the permission and records denials in the audit log.
"""
```

### J. Common mistakes when scoping a project like this

- Building "login" but no *session lifecycle* (refresh, revoke, logout-all).
- Treating "tenant" as a UI dropdown instead of a security boundary enforced in the database.
- Putting the role in the JWT and trusting it (the role then can't change for 15 minutes).

### K. Security notes

The threat model covers credential stuffing, token theft, CSRF, XSS token exfiltration,
cross-tenant access (BOLA/IDOR), privilege escalation, account enumeration and replay attacks.
Each one is mapped to a defence in [SECURITY.md](SECURITY.md) and in [Chapter 22](#chapter-22--security-best-practices-implemented-vs-recommended).

### L. Interview answer

> "I built a multi-tenant authentication and authorization platform: FastAPI and PostgreSQL on
> the backend, React on the frontend. Users sign up into an organisation, verify their email,
> log in with Argon2id-hashed passwords and optional TOTP MFA, and receive a 15-minute JWT plus
> a rotating refresh token kept in an HttpOnly cookie. Authorization is per-tenant RBAC that is
> re-read from the database on every request, and tenant isolation is enforced twice: in the
> query layer and by PostgreSQL Row-Level Security."

### M. Key takeaways

- It is an **identity layer**, not a business app.
- Three checks on every request: **who**, **which tenant**, **allowed?**
- The honest scope: no SSO/OIDC, no email change or account deletion, no job queue.

---

## Chapter 2 — System architecture

### A. What is it?

The architecture is the set of running pieces and how a request travels between them.

### B. Why does it matter?

Security properties come from *where* things happen. For example, "the refresh cookie is never
readable by JavaScript" holds only because the browser, Nginx/Vite and the API cooperate in a
specific way.

### C. Core concept: a layered monolith

The backend is one deployable FastAPI app with strict internal layers:

```
HTTP  →  middleware  →  endpoint (thin)  →  dependency (auth)  →  service (logic)  →  model/DB
```

Endpoints parse input and shape output. Services hold the business rules. Dependencies
authenticate and authorize. Models describe tables.

### D. How it works here: runtime components

| Component | Tech | Port (local) | Role |
|---|---|---|---|
| SPA | React 19 + Vite 8 | 5173 (dev) / 8080 (Docker, Nginx) | UI, keeps the access token in memory |
| API | FastAPI on Uvicorn | 8000 | All auth/authz logic |
| Database | PostgreSQL 17 | 5433 → 5432 | Source of truth, RLS enforcement |
| Cache | Redis 7.4 | 6379 | Rate limits, token denylist, one-time markers |
| Mail | Mailpit | 1025 SMTP / 8025 UI | Captures dev email |

### E. Architecture diagram

```
                           ┌──────────────────────────────────────────────┐
                           │                 BROWSER                      │
                           │  React SPA                                   │
                           │  • access token: JS memory only              │
                           │  • refresh token: HttpOnly cookie            │
                           │    (Path=/api/v1/auth, SameSite=Strict)      │
                           │  • csrf_token: readable cookie               │
                           └───────────────┬──────────────────────────────┘
                                           │ same origin: /api/*  (+ X-Token-Transport: cookie)
                                           ▼
                    ┌───────────────────────────────────────────────┐
                    │  Vite dev proxy (5173)  or  Nginx (8080)       │
                    │  serves SPA files, proxies /api and /health    │
                    └───────────────┬───────────────────────────────┘
                                    ▼
 ┌───────────────────────────────────────────────────────────────────────────────────┐
 │ FastAPI app  (backend/app/main.py)                                                │
 │                                                                                   │
 │  Middleware (outer → inner): RequestContext → TrustedHost → CORS                  │
 │      request-id, security headers         host allow-list    credentialed CORS    │
 │                                                                                   │
 │  Routers /api/v1: auth · users · mfa · roles · memberships · api-keys · tenants   │
 │      │                                                                            │
 │      ├── Depends(get_db) ──────────► AsyncSession (RLSSession, fail-closed)       │
 │      ├── Depends(require_permission("x:y"))                                       │
 │      │       └─ get_auth_context: JWT/API key → user → membership → role → perms │
 │      ▼                                                                            │
 │  Services: auth · mfa · rbac · membership · api_key · audit · email               │
 └───────┬───────────────────────────────────────┬──────────────────────┬────────────┘
         │ asyncpg (SET ROLE saas_app)           │ redis.asyncio        │ smtplib (thread)
         ▼                                       ▼                      ▼
 ┌────────────────────────────┐   ┌──────────────────────────┐  ┌───────────────────┐
 │ PostgreSQL 17               │   │ Redis 7.4                │  │ Mailpit (dev SMTP) │
 │ 15 tables + alembic_version │   │ rl:*  revoked:jti:*      │  │ UI :8025           │
 │ RLS FORCE on 5 tenant tables│   │ revoked:user:*  mfa:*    │  └───────────────────┘
 └────────────────────────────┘   └──────────────────────────┘
```

### F. Actual code: how the app is assembled

From [backend/app/main.py](../backend/app/main.py#L19-L66):

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.redis = create_redis_client()
    try:
        yield
    finally:
        await app.state.redis.aclose()
        await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME,
        ...
        lifespan=lifespan,
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None if settings.is_production else "/redoc",
        openapi_url=None if settings.is_production else "/openapi.json",
    )
    register_exception_handlers(app)

    # Order: last added runs first.
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins_list, allow_credentials=True, ...)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_hosts_list)
    app.add_middleware(RequestContextMiddleware)

    app.include_router(health_router)
    app.include_router(api_router, prefix="/api/v1")
    return app
```

*(Arguments shortened with `...`. See the file for the full CORS header lists.)*

### G. Line by line

- `lifespan`: runs once at startup and shutdown. It creates **one shared Redis client** on
  `app.state` and closes Redis and the DB pool cleanly on shutdown.
- `docs_url=None if settings.is_production`: Swagger UI and the OpenAPI schema are **hidden in
  production**, so the attack surface isn't advertised.
- `register_exception_handlers`: turns `DomainError` subclasses into JSON errors, and any
  unexpected exception into a generic 500 that includes a `request_id`.
- Middleware order: Starlette runs the **last added first**. So `RequestContextMiddleware`
  wraps everything, and every response, errors included, gets the request ID and security headers.
- `include_router(api_router, prefix="/api/v1")`: every business endpoint is versioned.

### H. Practical example: one request's path

`GET /api/v1/memberships` with `Authorization: Bearer eyJ…`

1. Nginx/Vite proxies it to `:8000`.
2. `RequestContextMiddleware` assigns `X-Request-ID`, `TrustedHost` checks the `Host` header,
   and CORS checks the origin.
3. The router matches `list_members` and FastAPI resolves its dependencies:
   `require_permission("memberships:read")` → `get_auth_context` → `get_db`.
4. `get_auth_context` decodes the JWT, checks Redis for revocation, loads the user, sets the RLS
   tenant, loads membership and role, then loads permissions.
5. The permission is present, so `membership_service.list_members(db, tenant_id)` runs.
6. PostgreSQL applies the RLS policy, so only this tenant's rows are visible.
7. A JSON list goes back with `Cache-Control: no-store` and `Content-Security-Policy: default-src 'none'`.

### I. Behind the scenes

- **One DB session per request** (`get_db` yields an `AsyncSession`). Each new transaction
  re-applies the tenant context through the `after_begin` hook ([Chapter 19](#chapter-19--multi-tenant-isolation)).
- **Redis is optional in development** (features fail open with a warning) but **required in
  production** (they fail closed with a 503).

### J. Common mistakes

- Putting business logic inside route functions. It can't be reused or unit tested.
- Creating a Redis or DB client per request instead of per process.
- Forgetting that middleware order is reversed.

### K. Security notes

- The SPA and API are served from the **same origin** through a proxy. That makes
  `SameSite=Strict` cookies work and removes most CORS risk.
- `TrustedHostMiddleware` blocks Host-header attacks such as poisoned password-reset links.

### L. Interview answer

> "It's a layered monolith: thin FastAPI routers, dependency-injected authentication and
> authorization, and services that hold the rules. PostgreSQL is the source of truth with
> Row-Level Security, and Redis handles fast ephemeral state: rate-limit counters, a token
> denylist and one-time markers. The React SPA talks to the API through a same-origin proxy so
> the refresh token can live in a strict HttpOnly cookie."

### M. Key takeaways

- Five runtime parts: SPA, proxy, API, Postgres, Redis (+ Mailpit in dev).
- Layers: endpoint → dependency → service → model.
- Same-origin deployment is a *security decision*, not just a convenience.

➡️ Deeper: [ARCHITECTURE_DEEP_DIVE.md](ARCHITECTURE_DEEP_DIVE.md)

---

## Chapter 3 — Technology stack and alternatives

### A. What is it?

The libraries and services the project depends on, pinned in
[backend/requirements.txt](../backend/requirements.txt) and
[frontend/package.json](../frontend/package.json).

### B–D. Why each one, and what else could have been used

**Backend**

| Need | Chosen (version pinned) | Why | Alternatives | Trade-off |
|---|---|---|---|---|
| Web framework | **FastAPI 0.168** / Starlette 1.10 | Async, dependency injection (ideal for auth), Pydantic validation, automatic OpenAPI | Django + DRF, Flask, Litestar | Django gives an admin panel and ORM batteries but is heavier; Flask needs more glue |
| Validation | **Pydantic 2.14** + pydantic-settings | Strict request models (`extra="forbid"`), typed config | marshmallow, attrs | — |
| ORM | **SQLAlchemy 2.1 async** + asyncpg 0.32 | Mature, explicit SQL control, session events (needed for RLS) | SQLModel, Tortoise, raw asyncpg | More verbose than SQLModel |
| Migrations | **Alembic 1.20** | Standard for SQLAlchemy | Django migrations, Atlas | — |
| Database | **PostgreSQL 17** | Row-Level Security, transactions, `FOR UPDATE` row locks, UUID | MySQL (no RLS), CockroachDB | RLS is the deciding feature |
| Cache | **Redis 7.4** (redis-py 8.2) | Atomic `INCR`, `SET NX`, TTLs | Memcached (no `SET NX` semantics needed here), DB tables | Extra infrastructure |
| Passwords | **pwdlib[argon2]** (Argon2id) | Memory-hard, the OWASP first choice | bcrypt, scrypt, PBKDF2 | bcrypt truncates input at 72 bytes |
| JWT | **PyJWT 2.15** (HS256) | Small and well-maintained | python-jose, Authlib | HS256 = one shared secret; RS256 would allow verification by other services |
| Encryption | **cryptography** (Fernet) | Authenticated symmetric encryption for TOTP secrets | AES-GCM directly, KMS | Key management is up to you |
| TOTP | **PyOTP 2.12** + qrcode 8.3 | RFC 6238, QR as SVG | — | — |
| Server | **Uvicorn 0.56** | ASGI, proxy-header support | Hypercorn, Gunicorn + Uvicorn workers | — |

**Frontend**

| Need | Chosen | Why | Alternatives |
|---|---|---|---|
| UI | **React 19** + TypeScript | Ecosystem, typing | Vue, Svelte, Angular |
| Build | **Vite 8** | Fast dev server with a proxy (same-origin cookies) | Next.js (adds SSR), webpack |
| Server state | **TanStack Query 5** | Caching, invalidation, loading states | SWR, Redux Toolkit Query |
| Routing | **React Router 7** | Nested layouts, guards as components | TanStack Router |
| HTTP | **axios** | Interceptors (attach token, single-flight refresh) | fetch + wrapper |
| Icons | lucide-react | — | — |
| E2E tests | **Playwright 1.66** (Chrome channel) | Real browser, auto-waits | Cypress |
| TOTP in tests | otpauth | Generates codes inside E2E tests | — |

**Infrastructure:** Docker, Docker Compose, Nginx (unprivileged image), Mailpit.

### E. Diagram: who talks to whom

```
React ──axios──► FastAPI ──SQLAlchemy/asyncpg──► PostgreSQL
                   │  └──redis-py──────────────► Redis
                   └──smtplib (thread)─────────► Mailpit / SMTP
```

### F–G. Actual code: the hash choice in one line

[backend/app/core/security.py](../backend/app/core/security.py#L17-L19):

```python
password_hasher = PasswordHash.recommended()  # Argon2id
# Used to equalise timing when the account does not exist (user enumeration).
_DUMMY_HASH = password_hasher.hash(secrets.token_urlsafe(16))
```

- `PasswordHash.recommended()` returns an Argon2id hasher with pwdlib's recommended parameters.
- `_DUMMY_HASH` is computed once at import. It is used when the user doesn't exist, so the
  response takes about the same time as a real check.

### H. Practical example

An Argon2id hash looks like `$argon2id$v=19$m=…,t=…,p=…$<salt>$<hash>`. The algorithm, its
parameters and the salt are all stored in the string, so parameters can be raised later without
breaking old hashes.

### I. Behind the scenes

FastAPI runs on one event loop. Argon2 hashing is CPU-bound and **runs on the event loop** in
this code: `hash_password` is a normal synchronous call. Under heavy login load that blocks other
requests while it runs. A recommended improvement is to run it in `asyncio.to_thread` or a process
pool. **This is not done today.**

### J. Common mistakes

- Choosing a library because it's popular without checking one critical feature (here: RLS → Postgres).
- Using `python-jose` without pinning algorithms (alg-confusion history).
- Picking bcrypt and not knowing about the 72-byte limit.

### K. Security notes

- Backend dependencies are pinned exactly (`==`) in requirements.txt; frontend dependencies use caret ranges in package.json, locked by package-lock.json (`npm ci` in the Dockerfile).
- HS256 is fine for a single service. If other services need to *verify* tokens, move to RS256
  or EdDSA with a JWKS endpoint (**not implemented**).

### L. Interview answer

> "FastAPI for async and dependency injection, which maps naturally to auth guards. PostgreSQL
> specifically for Row-Level Security. Redis for atomic counters and one-time markers. Argon2id
> for passwords, PyJWT with a pinned algorithm, Fernet to encrypt TOTP secrets at rest. On the
> frontend: React, TanStack Query for server state, and axios interceptors for the token refresh."

### M. Key takeaways

- Each tool was chosen for a *specific security capability*.
- Know at least one alternative and its trade-off for each choice.
- A known limitation: password hashing runs on the event loop.

---
---

# PART 2: FOUNDATIONS

---

## Chapter 4 — Project structure

### A. What is it?

The folder layout. Each folder has one job, which makes the code easy to find and the rules easy to enforce.

### B. Why does it matter?

In auth code, *where* logic lives is a security property. If permission checks are scattered
across route functions, one will be forgotten. Here they live in one place: `app/api/deps.py`.

### C. The tree (real, generated from the repository)

```
.
├── .env.example                 ← template of every setting (no real secrets)
├── docker-compose.yml           ← postgres, redis, mailpit (+ backend/frontend with --profile app)
├── README.md
├── docs/                        ← you are here
├── backend/
│   ├── Dockerfile, docker-entrypoint.sh, requirements*.txt, pyproject.toml
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── env.py               ← reads DATABASE_URL from settings, async migrations
│   │   └── versions/            ← 6 migrations (see Chapter 6)
│   ├── app/
│   │   ├── main.py              ← create_app(): middleware, routers, lifespan
│   │   ├── api/
│   │   │   ├── deps.py          ← AUTHN + AUTHZ dependencies (the most important file)
│   │   │   ├── cookies.py       ← refresh cookie + CSRF double-submit
│   │   │   ├── health.py        ← /health, /health/live, /health/ready
│   │   │   └── v1/
│   │   │       ├── router.py    ← includes the 7 endpoint routers
│   │   │       └── endpoints/   ← auth, users, mfa, roles, memberships, api_keys, tenants
│   │   ├── core/
│   │   │   ├── config.py        ← Settings (pydantic-settings) + production validation
│   │   │   ├── security.py      ← Argon2id, token generation, SHA-256, JWT encode/decode
│   │   │   ├── token_store.py   ← Redis access-token revocation, one-time markers
│   │   │   ├── rate_limit.py    ← Redis fixed-window limiter
│   │   │   ├── crypto.py        ← Fernet encryption for TOTP secrets
│   │   │   ├── redis.py, logging.py, exceptions.py
│   │   ├── db/session.py        ← engine, RLSSession, tenant/system context
│   │   ├── middleware/request_context.py ← request ID + security headers
│   │   ├── models/              ← SQLAlchemy tables
│   │   ├── schemas/             ← Pydantic request/response models
│   │   └── services/            ← business logic (auth, mfa, rbac, membership, api_key, audit, email)
│   ├── scripts/smoke_e2e.py     ← live HTTP smoke test against a running stack
│   └── tests/
│       ├── conftest.py, helpers.py
│       ├── unit/test_security.py
│       ├── integration/test_auth_flows.py, test_mfa_and_api_keys.py
│       └── security/test_rls.py, test_tenant_isolation.py
└── frontend/
    ├── Dockerfile, nginx.conf, vite.config.ts, playwright.config.ts
    ├── e2e/app.spec.ts, helpers.ts   ← Playwright browser tests
    └── src/
        ├── main.tsx, App.tsx         ← providers + routes
        ├── lib/api.ts                ← axios client, token memory, single-flight refresh
        ├── lib/nav.ts, types.ts, format.ts
        ├── auth/AuthContext.tsx      ← session state, login/logout, can()
        ├── auth/guards.tsx           ← RequireAuth, GuestOnly, RequirePermission
        ├── components/layout/, components/ui/
        └── pages/public/*, pages/app/*
```

### D. How the layers depend on each other

```
endpoints ──► deps ──► services ──► models
    │           │          │
    └──► schemas └──► core ◄┘      (core never imports endpoints or services)
```

Rules you can see in the code:

- **Endpoints** never write SQL for business rules. They call a service, record an audit event and commit.
- **Services** never see `Request` or HTTP status codes directly. They raise `DomainError`
  subclasses, which [exceptions.py](../backend/app/core/exceptions.py) maps to 400/401/403/404/409.
- **Services leave committing to the caller** unless stated otherwise (see the docstring of
  [auth_service.py](../backend/app/services/auth_service.py#L1-L6)).

### E. Diagram: from a request to a table

```
POST /api/v1/roles
   │
   ▼ endpoints/roles.py::create_role          (parses CreateRoleRequest, calls service)
   ▼ deps.require_permission("roles:create")  (who? which tenant? allowed?)
   ▼ services/rbac_service.create_role        (validate_grant, uniqueness, insert)
   ▼ models/role.py, membership.RolePermission (tables)
   ▼ services/audit_service.record_audit_event ("role.created")
   ▼ db.commit()
```

### F. Actual code: the router that ties it together

[backend/app/api/v1/router.py](../backend/app/api/v1/router.py) includes seven routers:
`auth`, `users`, `mfa`, `roles`, `memberships`, `api_keys` and `tenants`. Each endpoint module
declares its own `APIRouter(prefix=..., tags=[...])`, for example:

```python
router = APIRouter(prefix="/auth", tags=["Authentication"])
```

### G–I. Line by line, example, behind the scenes

- `prefix="/auth"` plus the `/api/v1` prefix in `main.py` gives `/api/v1/auth/login`.
- `tags` group the endpoints in Swagger UI (`/docs`, development only).
- Schemas live in `app/schemas/`, so the same `TokenResponse` is reused by login, MFA, refresh,
  switch-tenant and change-password.

### J. Common mistakes

- A `utils.py` that becomes a dumping ground. Here, helpers are grouped by concern (`security`, `crypto`, `token_store`).
- Models importing services. That creates circular imports.

### K. Security notes

Centralising authorization in `deps.py` means **an endpoint is protected by its signature**:
reviewing `Depends(require_permission("…"))` is enough to know who can call it.

### L. Interview answer

> "The backend is split into api, core, db, models, schemas and services. Endpoints are thin.
> All authentication and authorization lives in one dependency module, and the business rules are
> in services that raise domain errors instead of HTTP errors, which makes them testable."

### M. Key takeaways

- Most important files: `api/deps.py`, `core/security.py`, `db/session.py`, `services/auth_service.py`.
- Endpoint → dependency → service → model.
- Tests are split by purpose: unit, integration, security.

---

## Chapter 5 — FastAPI fundamentals with real code

### A. What is it?

FastAPI is a Python web framework. You declare a function with type hints and FastAPI handles
routing, validation, dependency injection and OpenAPI docs.

### B. Why it fits authentication

Authentication is mostly *"before this function runs, make sure X"*. FastAPI's `Depends()` is
exactly that: a chain of functions that run first, can fail with 401/403, and hand their result to the next.

### C. Core concepts you need

| Concept | One-liner | Where in this repo |
|---|---|---|
| Path operation | `@router.post("/login")` maps a URL and method to a function | every endpoint file |
| Request body model | A Pydantic class; invalid input → automatic 422 | `app/schemas/*.py` |
| `response_model` | Filters and validates the output (never leak extra fields) | `response_model=TokenResponse` |
| `Depends()` | Dependency injection; results are cached per request | `get_db`, `require_permission` |
| `async def` | Runs on the event loop; `await` for I/O | everywhere |
| `BackgroundTasks` | Runs a function *after* the response is sent | email sending |
| Exception handlers | Turn exceptions into JSON | `register_exception_handlers` |
| Lifespan | Startup/shutdown hooks | Redis client, engine dispose |

### D. How a request is processed

1. Starlette matches the route.
2. FastAPI resolves the **dependency graph**. Shared dependencies such as `get_db` run **once
   per request** and the result is reused.
3. The body is parsed into the Pydantic model. On failure it returns 422 with the field errors.
4. Your function runs.
5. The return value is validated against `response_model` and serialised.
6. Background tasks run.

### E. Diagram: dependency resolution for `PATCH /api/v1/memberships/{id}`

```
update_membership(membership_id, payload, request, ctx, db)
                                            │        │
          ┌─────────────────────────────────┘        └── get_db()  ◄─ one AsyncSession,
          ▼                                                   ▲        shared by everyone
 require_permission("memberships:update").checker             │
          │  needs ctx ─► get_auth_context ───────────────────┤
          │                 ├─ bearer_scheme (HTTPBearer)     │
          │                 ├─ Header X-API-Key               │
          │                 └─ uses db ───────────────────────┘
          └─ missing perm? → audit "authz.denied" + 403
```

### F. Actual code: a complete endpoint

[backend/app/api/v1/endpoints/auth.py](../backend/app/api/v1/endpoints/auth.py#L55-L78):

```python
@router.post("/register", response_model=MessageResponse, status_code=status.HTTP_202_ACCEPTED)
async def register(
    payload: RegisterRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    await enforce_rate_limit(
        request, f"register:{client_ip(request)}", settings.RATE_LIMIT_REGISTER_PER_IP, 3600
    )
    created = await auth_service.register_user(
        db,
        name=payload.name,
        email=str(payload.email),
        password=payload.password,
        company_name=payload.company_name,
        meta=RequestMeta.from_request(request),
    )
    if created is None:  # already registered: same response, owner gets a heads-up email
        background_tasks.add_task(email_service.send_account_exists_email, str(payload.email).strip().lower())
    else:
        user, token = created
        background_tasks.add_task(email_service.send_verification_email, user.email, token)
    return MessageResponse(message="Registration received. Check your email to verify your account.")
```

### G. Line by line

| Line | Meaning |
|---|---|
| `@router.post("/register", …, status_code=202)` | 202 Accepted: "we got it, check your email". It doesn't say whether an account was created |
| `payload: RegisterRequest` | Body is validated by Pydantic: name 2–100 chars, a valid email, strong password, company 2–150 chars, no extra fields |
| `request: Request` | Raw request, used for the client IP and User-Agent |
| `background_tasks: BackgroundTasks` | The email is sent *after* the response, so the response time doesn't reveal whether SMTP was used |
| `db: AsyncSession = Depends(get_db)` | One DB session for this request |
| `enforce_rate_limit(..., 20/hour per IP)` | Throws 429 before any expensive work |
| `register_user(...)` | All the logic lives in the service |
| `if created is None` | The email already exists. The response is **identical**, and the real owner gets a "you already have an account" email |

### H. Practical example

```http
POST /api/v1/auth/register
Content-Type: application/json

{"name":"Alice Doe","email":"alice@example.com","password":"<a strong passphrase>","company_name":"Acme"}
```

```http
HTTP/1.1 202 Accepted
{"message":"Registration received. Check your email to verify your account."}
```

Send an extra field such as `"is_admin": true` and you get **422**, because every request model
extends `StrictModel` with `extra="forbid"`
([schemas/auth.py](../backend/app/schemas/auth.py#L31-L33)).

### I. Behind the scenes

- `Depends(get_db)` is a generator dependency: the session is opened before the endpoint and
  closed after the response ([db/session.py](../backend/app/db/session.py#L114-L116)).
- `response_model` strips anything not declared. This is defence-in-depth against accidentally
  returning a hash.
- `response_model_exclude_none=True` on token endpoints means `refresh_token` disappears from the
  JSON entirely when it is null (cookie transport).

### J. Common mistakes

- Using a blocking library (`requests`, sync DB drivers) inside `async def`. It freezes the loop.
  *This project sends SMTP with `asyncio.to_thread` for exactly this reason.*
- Returning ORM objects without a `response_model`, which leaks columns.
- Forgetting `extra="forbid"`, which allows mass-assignment (`{"role":"Admin"}`).

### K. Security notes

- 422 errors come from FastAPI's default handler and echo the field location and message, not
  internal state.
- Unhandled exceptions return `{"detail":"Internal server error.","request_id":…}`. There is no stack trace.

### L. Interview answer

> "FastAPI's dependency injection is the backbone: `require_permission('roles:create')` is a
> dependency that itself depends on authentication and the DB session, so a route's signature
> declares its security. Pydantic models with `extra='forbid'` stop mass-assignment, and
> `response_model` stops data leaks on the way out."

### M. Key takeaways

- `Depends` = reusable, per-request-cached guards.
- Pydantic validates input; `response_model` filters output.
- Never block the event loop.

---

## Chapter 6 — Database design and migrations

### A. What is it?

The tables that store identities, organisations, permissions and security state, plus Alembic
migrations that create them step by step.

### B. Why it matters

The schema encodes security rules that hold even if application code has a bug. Examples: a
lowercase-email `CHECK`, a composite foreign key that makes cross-tenant role assignment
impossible, and RLS policies.

### C. Core concepts

- **UUID primary keys** (`uuid4`) everywhere. IDs can't be guessed or enumerated
  ([models/base.py](../backend/app/models/base.py#L12-L17)).
- **Timestamps** `created_at` / `updated_at` with `server_default=now()`.
- **Store hashes, never raw secrets**: `password_hash` (Argon2id), and `token_hash` / `secret_hash` / `code_hash` (SHA-256).
- **Tenant-owned tables carry `tenant_id`** and are protected by RLS.

### D. The tables (15 + `alembic_version`)

| Table | Purpose | Tenant-scoped (RLS)? |
|---|---|---|
| `tenants` | Organisations: `name`, `slug` (unique), `is_active` | no (global) |
| `users` | Global identities: `email` (unique, lowercase CHECK), `password_hash`, `is_email_verified`, `is_active`, `mfa_enabled` | no (global) |
| `permissions` | Global catalogue of 17 codes | no |
| `roles` | Per-tenant roles: `name`, `is_system`; UNIQUE (tenant_id, name) | **yes** |
| `role_permissions` | Role ↔ permission join (composite PK) | no (reached via role) |
| `tenant_memberships` | User ↔ tenant with `role_id`, `status`, `department`* | **yes** |
| `invitations` | Pending invites: `email`, `role_id`, `token_hash`, `status`, `expires_at` | **yes** |
| `api_keys` | `key_prefix` (unique), `secret_hash`, `scopes` JSON, `expires_at` | **yes** |
| `audit_logs` | Security events, `tenant_id` nullable | **yes** |
| `refresh_tokens` | `token_hash`, `family_id`, `replaced_by_id`, `revoked_at`, `expires_at`, `user_agent`, `ip_address` | no (user-scoped, accessed by hash) |
| `email_verification_tokens` | `token_hash`, `expires_at`, `used_at` | no |
| `password_reset_tokens` | `token_hash`, `expires_at`, `used_at` | no |
| `mfa_methods` | One per user: `encrypted_secret` (Fernet), `is_verified` | no |
| `mfa_recovery_codes` | `code_hash`, `used_at` | no |
| `login_attempts` | `email`, `ip_address`, `succeeded`, `failure_reason` | no |

\* `department` exists in the model but **no endpoint or service reads or writes it**. It is an unused column.

### E. ER diagram

```
                      ┌──────────────┐
                      │   tenants    │
                      │ id PK        │
                      │ slug UNIQUE  │
                      └──────┬───────┘
            ┌────────────────┼──────────────────────┬────────────────┬───────────────┐
            │1               │1                     │1               │1              │1 (SET NULL)
            ▼*               ▼*                     ▼*               ▼*              ▼*
     ┌────────────┐  ┌───────────────────┐  ┌──────────────┐  ┌────────────┐  ┌────────────┐
     │   roles    │  │tenant_memberships │  │ invitations  │  │  api_keys  │  │ audit_logs │
     │ id PK      │◄─┤ role_id,tenant_id │  │ role_id FK───┼─►│ created_by │  │ user_id?   │
     │ tenant_id  │  │  → roles(id,      │  │ token_hash U │  │ key_prefix U│ │ event_type │
     │ UQ(tenant, │  │    tenant_id)     │  │ status       │  │ secret_hash│  │ details    │
     │    name)   │  │ user_id FK        │  └──────────────┘  └─────┬──────┘  └────────────┘
     │ UQ(id,     │  │ UQ(tenant,user)   │                          │
     │   tenant)  │  │ status            │                          │ created_by_user_id
     └─────┬──────┘  └─────────┬─────────┘                          │
           │1                  │*                                   │
           ▼*                  │1                                   ▼
  ┌──────────────────┐   ┌─────┴──────────────────────────────────────────────┐
  │ role_permissions │   │                     users                          │
  │ PK(role_id,      │   │ id PK · email UNIQUE CHECK(email = lower(email))   │
  │    permission_id)│   │ password_hash · is_email_verified · is_active     │
  └────────┬─────────┘   │ mfa_enabled                                        │
           │*            └──┬──────────┬────────────┬────────────┬────────────┘
           ▼1               │1         │1           │1           │1
  ┌──────────────┐          ▼*         ▼*           ▼*           ▼1 / *
  │ permissions  │  refresh_tokens  email_verif.  password_   mfa_methods (1)
  │ code UNIQUE  │  family_id       _tokens       reset_tokens mfa_recovery_codes (*)
  └──────────────┘  replaced_by_id→self
                    tenant_id → tenants
```

### F. Actual code: the composite foreign key that blocks cross-tenant roles

[backend/app/models/membership.py](../backend/app/models/membership.py) (abridged; multi-line calls joined onto single lines):

```python
class TenantMembership(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "tenant_memberships"

    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", name="uq_membership_tenant_user"),
        UniqueConstraint("id", "tenant_id", name="uq_membership_id_tenant"),
        ForeignKeyConstraint(
            ["role_id", "tenant_id"],
            ["roles.id", "roles.tenant_id"],
            ondelete="RESTRICT",
            name="fk_membership_role_tenant",
        ),
    )
```

### G. Line by line

- `UniqueConstraint("tenant_id", "user_id")`: a user can be in a tenant **at most once**.
- `ForeignKeyConstraint(["role_id","tenant_id"] → roles(id, tenant_id))`: the membership's
  role must be a role **of the same tenant**. Even if a bug passed a role ID from another
  tenant, PostgreSQL would reject the insert. This needs `roles` to have `UNIQUE (id, tenant_id)`
  (`uq_roles_id_tenant` in [models/role.py](../backend/app/models/role.py)).
- `ondelete="RESTRICT"`: a role in use can't be deleted at the DB level. The service also
  checks this and returns 409 ([rbac_service.delete_role](../backend/app/services/rbac_service.py#L180-L188)).

> ⚠️ **Limitation:** `invitations.role_id` has only a **single-column** FK to `roles.id`. Cross-tenant
> role IDs on invitations are blocked in the service (`get_tenant_role` returns 404) and by RLS,
> not by a composite FK.

### H. Practical example: what registration writes

Registering "Acme" for alice@example.com inserts, in **one transaction**:

```
tenants                  (Acme, slug "acme-1a2b3c4d")
users                    (alice@example.com, argon2id hash, is_email_verified=false)
roles                    Admin (is_system), Member (is_system)
role_permissions         17 rows for Admin + 4 rows for Member
tenant_memberships       Alice → Admin, status "active"
email_verification_tokens sha256(token), expires_at = now + 30 min
audit_logs               "auth.registered"
```

### I. Migrations: the chain

Alembic reads the DB URL from settings, never from `alembic.ini`
([alembic/env.py](../backend/alembic/env.py#L13-L14)):

```python
# The URL comes from the environment / .env - never hard-code credentials in alembic.ini.
config.set_main_option("sqlalchemy.url", settings.DATABASE_URL.replace("%", "%%"))
```

| # | Revision | What it does |
|---|---|---|
| 1 | [`03cd45c43c62`](../backend/alembic/versions/03cd45c43c62_create_core_identity_tables.py) | Core identity: tenants, users, roles, permissions, memberships, role_permissions |
| 2 | [`d37814501f67`](../backend/alembic/versions/d37814501f67_add_email_verification_tokens.py) | Email verification tokens |
| 3 | [`4224ef76bd88`](../backend/alembic/versions/4224ef76bd88_add_refresh_tokens.py) | Refresh tokens |
| 4 | [`75ffdcdd6f3e`](../backend/alembic/versions/75ffdcdd6f3e_add_security_mfa_api_keys_audit_logs_.py) | login_attempts, api_keys, audit_logs, mfa_methods, mfa_recovery_codes, password_reset_tokens, invitations |
| 5 | [`a7c3e9d2b4f1`](../backend/alembic/versions/a7c3e9d2b4f1_session_metadata_and_rbac_backfill.py) | Session metadata columns + index; seeds the 17-permission catalogue; backfills Admin/Member permissions |
| 6 | [`b8d4f0e3c5a2`](../backend/alembic/versions/b8d4f0e3c5a2_row_level_security.py) | Creates `saas_app` role, grants, ENABLE + FORCE RLS, `tenant_isolation` policies |

Commands (run from `backend/`):

```bash
alembic upgrade head        # apply all
alembic current             # show the applied revision
alembic downgrade -1        # roll back one (RLS downgrade drops policies; keeps the role)
alembic revision --autogenerate -m "describe change"   # new migration (review it by hand!)
```

### J. Common mistakes

- Using autoincrement integer IDs in a multi-tenant API (they are enumerable: `/roles/1`, `/roles/2`…).
- Storing emails with mixed case. "Alice@example.com" and "alice@example.com" become two accounts.
  This project normalises to lowercase in code **and** enforces it with `CHECK (email = lower(email))`.
- Editing an already-applied migration instead of adding a new one.
- Trusting `--autogenerate` blindly. It does not generate RLS policies, roles or seed data.

### K. Security notes

- No raw tokens are stored anywhere. A DB dump doesn't let an attacker log in, verify an email or reset a password.
- TOTP secrets *must* be reversible (the server must compute codes), so they are **encrypted**
  with Fernet, not hashed.
- The `saas_app` role has no access to `alembic_version` (`REVOKE ALL`).

### L. Interview answer

> "Users are global and tenants are separate; a membership table joins them with a per-tenant
> role. Roles are tenant-owned, and a composite foreign key on (role_id, tenant_id) makes it
> impossible at the database level to give a member another tenant's role. All secrets are
> stored as hashes, except TOTP seeds, which are Fernet-encrypted because the server needs them.
> Six Alembic migrations build it, and the last one enables forced Row-Level Security."

### M. Key takeaways

- 15 tables: identities are global, authorization data is per-tenant.
- Constraints enforce invariants even if code is wrong.
- Hash tokens; encrypt only what must be recovered.

➡️ Deeper: [DATABASE_SCHEMA_EXPLAINED.md](DATABASE_SCHEMA_EXPLAINED.md)

---
---

# PART 3: AUTHENTICATION

---

## Chapter 7 — User registration

### A. What is it?

Creating a new account. Here, signing up also creates a **new organisation** that the user owns.

### B. Why do we need it (and why is it hard)?

The naive version (`INSERT INTO users`, return 201) has three problems:
1. **Account enumeration.** "Email already registered" tells an attacker who your customers are.
2. **Partial state.** If creating the user succeeds but creating the tenant fails, you have an orphan.
3. **Unverified email.** Anyone could register someone else's address.

### C. Core concept

*Registration is a request, not a result.* The API always answers "check your email". What
actually happens depends on whether the email exists, and only the mailbox owner learns that.

### D. How it works here

1. Rate limit: 20 registrations per IP per hour.
2. Normalise the email (`strip().lower()`).
3. Switch the session to **system context** (registration legitimately creates rows for a tenant
   that doesn't exist yet).
4. If the email exists: hash the password anyway (equal timing), audit `auth.registration_duplicate`,
   return `None`. The endpoint emails the real owner "you already have an account".
5. Otherwise, in one transaction: tenant + user + system roles (Admin, Member) + Admin membership
   + verification token (hash only) + audit `auth.registered`.
6. A unique violation caused by a race on the same email is treated as a duplicate.
7. The response is always `202 {"message": "Registration received…"}`.

### E. Diagram

```
Browser                 API /auth/register             auth_service.register_user          DB
   │  POST {name,email,pw,company}  │                              │                        │
   │───────────────────────────────►│ rate limit register:{ip}     │                        │
   │                                │ Pydantic: StrongPassword…    │                        │
   │                                │─────────────────────────────►│ set_system_context     │
   │                                │                              │ SELECT users.id WHERE  │
   │                                │                              │   email = lower(email) ─►
   │                                │                              │◄─ exists? ─────────────│
   │                                │          ┌── yes ────────────┤ hash_password (timing) │
   │                                │          │                   │ audit duplicate, commit│
   │                                │◄─ None ──┘                   │                        │
   │                                │          └── no ─────────────┤ INSERT tenant, user    │
   │                                │                              │ create_default_roles   │
   │                                │                              │ INSERT membership(Admin)
   │                                │                              │ INSERT verif token hash│
   │                                │                              │ audit, COMMIT ─────────►
   │                                │◄─ (user, raw_token) ─────────│                        │
   │◄── 202 "Registration received" │ BackgroundTasks: send email (verify OR account-exists)
```

### F. Actual code

[backend/app/services/auth_service.py](../backend/app/services/auth_service.py#L149-L195):

```python
async def register_user(
    db: AsyncSession, *, name: str, email: str, password: str, company_name: str, meta: RequestMeta
) -> tuple[User, str] | None:
    normalized_email = email.strip().lower()
    await set_system_context(db)
    if (await db.execute(select(User.id).where(User.email == normalized_email))).first():
        hash_password(password)  # keep response timing identical to a real registration
        await record_audit_event(
            db, "auth.registration_duplicate", details={"email": normalized_email}, meta=meta
        )
        await db.commit()
        return None

    tenant = Tenant(name=company_name.strip(), slug=create_tenant_slug(company_name), is_active=True)
    user = User(
        name=name.strip(),
        email=normalized_email,
        password_hash=hash_password(password),
        is_email_verified=False,
        is_active=True,
        mfa_enabled=False,
    )
    db.add_all([tenant, user])
    await db.flush()
    admin_role = await create_default_roles(db, tenant.id)
    db.add(TenantMembership(tenant_id=tenant.id, user_id=user.id, role_id=admin_role.id, status="active"))

    raw_token = generate_token()
    db.add(
        EmailVerificationToken(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            expires_at=_now() + timedelta(minutes=settings.EMAIL_VERIFICATION_EXPIRE_MINUTES),
        )
    )
    await record_audit_event(db, "auth.registered", user_id=user.id, tenant_id=tenant.id, meta=meta)
    try:
        await db.commit()
    except IntegrityError:  # concurrent registration of the same email
        await db.rollback()
        return None
    return user, raw_token
```

The password policy is in [schemas/auth.py](../backend/app/schemas/auth.py#L6-L27) (abridged; the long message is one line here):

```python
def _password_policy(value: str) -> str:
    """>= 12 chars and at least 3 character classes (or a 16+ char passphrase)."""
    if len(value) < 12:
        raise ValueError("Password must be at least 12 characters long.")
    classes = sum([...])  # abridged: how many of lower/upper/digit/symbol are present
    if len(value) < 16 and classes < 3:
        raise ValueError("Use at least 3 of: lowercase, uppercase, digits, symbols - or a passphrase of 16+ characters.")
    if len(set(value)) < 5:
        raise ValueError("Password is too repetitive.")
    return value

StrongPassword = Annotated[str, Field(min_length=12, max_length=128), AfterValidator(_password_policy)]
```

### G. Line by line

| Code | Why |
|---|---|
| `email.strip().lower()` | One canonical form. The DB `CHECK` also enforces lowercase |
| `set_system_context(db)` | Turns on the RLS bypass for this trusted flow, so roles and memberships can be inserted for a brand-new tenant |
| `hash_password(password)` in the duplicate branch | Argon2 is slow (~tens of ms). Skipping it would make duplicates measurably faster, which is a timing oracle |
| `return None` | The caller must respond exactly as for success |
| `create_tenant_slug` | `"Acme Inc!"` → `acme-inc-<8 hex>`. The random suffix avoids collisions and guessable slugs |
| `db.flush()` | Sends INSERTs so `tenant.id`/`user.id` exist for the foreign keys, without committing |
| `create_default_roles` | Admin (all 17 permissions) + Member (4 read permissions). Returns Admin |
| `generate_token()` | 32 random bytes, URL-safe (~43 chars). Only the **SHA-256** is stored |
| `except IntegrityError` | Two simultaneous sign-ups with the same email: the unique index decides, the loser gets the same 202 |
| `max_length=128` | Caps Argon2 input size (prevents CPU exhaustion with megabyte passwords) |

### H. Practical example

| Input | Response | Email sent |
|---|---|---|
| New `alice@example.com` | 202, generic message | "Verify your email address" with `/verify-email?token=…` |
| Existing `alice@example.com` | 202, **same** message | "You already have an account" (no token) |
| Password `"password"` | 422, "Password must be at least 12 characters long." | none |
| Extra field `"role":"Admin"` | 422 (extra forbidden) | none |
| 21st attempt in an hour from one IP | 429 with `Retry-After` | none |

### I. Behind the scenes

- The test [`test_registration_validation_and_duplicates`](../backend/tests/integration/test_auth_flows.py#L35)
  asserts the duplicate response body is **identical** to the first one.
- Email is sent by `BackgroundTasks` after the response. With `EMAIL_BACKEND=console` the log
  line deliberately omits the link: `"Email (%s) to %s: %s [link omitted]"`.
- The user **cannot log in yet** (`is_email_verified=false` → 403 "Email address not verified.").

### J. Common mistakes

- Returning 409 Conflict for duplicate emails (this project *had* that bug and fixed it).
- Committing the user, then creating the tenant in a second transaction.
- Logging the verification link in the console in development and forgetting it in production.
- Enforcing password rules only in the frontend.

### K. Security notes

- Enumeration: same status code, same body, similar timing, and the owner is notified.
- Remaining enumeration surface: rate-limit 429s are per IP, not per email, so they reveal nothing.
- ⚠️ No breached-password check (e.g. HaveIBeenPwned k-anonymity API). **Not implemented**; recommended.
- ⚠️ No CAPTCHA or bot protection. **Not implemented**; rate limiting is the only control.

### L. Interview answer

> "Registration is atomic and enumeration-safe. One transaction creates the organisation, the
> user with an Argon2id hash, the Admin and Member system roles, the owner's Admin membership,
> and a verification token, of which only the SHA-256 is stored. If the email already exists we
> still hash the password for equal timing, return the same 202, and email the real owner instead."

### M. Key takeaways

- 202 + email = no enumeration.
- One transaction for all the rows.
- The DB unique index is the final arbiter of races.

---

## Chapter 8 — Email verification

### A. What is it?

Proving the user controls the email address by sending a secret link to it.

### B. Why?

Without it, someone could register `ceo@customer.example.com`, and invitations, password resets and
notifications would go to an account the real person never created.

### C. Core concept: single-use, short-lived, hashed tokens

```
raw token  ──email──►  user's inbox        (only place the raw value exists)
sha256(raw) ────────►  email_verification_tokens.token_hash
```

### D. How it works here

- Token lifetime: **30 minutes** (`EMAIL_VERIFICATION_EXPIRE_MINUTES`).
- `POST /auth/verify-email {"token": "..."}` looks the token up by hash, **locks the row**
  (`FOR UPDATE`), checks it's unused and unexpired, sets `users.is_email_verified = true` and `used_at = now`.
- `POST /auth/resend-verification {"email": ...}` always answers 202 with
  *"If the address is registered, you will receive an email shortly."* For an existing
  unverified user it **invalidates all older links** and sends a new one.
- Rate limits: 20 per IP per 15 min, and for resend also **3 per email per 15 min**.

### E. Diagram

```
User clicks link ─► SPA /verify-email?token=T ─► POST /api/v1/auth/verify-email {token:T}
                                                     │
                       SELECT … WHERE token_hash = sha256(T) FOR UPDATE
                                                     │
                  ┌──────── not found / used / expired ────────┐
                  ▼                                            ▼ valid
          400 "Invalid or expired verification link."   users.is_email_verified = true
                                                         token.used_at = now
                                                         audit auth.email_verified, COMMIT
                                                         200 "Email verified successfully…"
```

### F. Actual code

[auth_service.verify_email](../backend/app/services/auth_service.py#L198-L216):

```python
async def verify_email(db: AsyncSession, raw_token: str) -> bool:
    record = (
        await db.execute(
            select(EmailVerificationToken)
            .where(EmailVerificationToken.token_hash == hash_token(raw_token))
            .with_for_update()  # concurrent consumption -> exactly one winner
        )
    ).scalar_one_or_none()
    now = _now()
    if record is None or record.used_at is not None or record.expires_at <= now:
        return False
    user = await db.get(User, record.user_id)
    if user is None:
        return False
    user.is_email_verified = True
    record.used_at = now
    await record_audit_event(db, "auth.email_verified", user_id=user.id)
    await db.commit()
    return True
```

### G. Line by line

- `hash_token(raw_token)`: we can only look up by hash because that's all we stored.
- `.with_for_update()`: if two tabs submit the same link at once, the second waits for the
  first's commit, then sees `used_at` set and fails. Proven by
  [`test_concurrent_verification_has_one_winner`](../backend/tests/integration/test_auth_flows.py#L88).
- `record.expires_at <= now`: expiry is checked in application time (UTC-aware).
- One error for all failure cases: the caller can't tell "expired" from "never existed".

### H. Practical example

1. Email body: `http://localhost:5173/verify-email?token=Qm9…` (valid for 30 minutes).
2. The SPA page reads `token` from the URL and POSTs it.
3. First click: 200. Second click: 400. After 31 minutes: 400.

### I. Behind the scenes

- `email_service._link()` URL-encodes the token: `quote(token)`.
- In tests the `memory` backend stores sent emails in `email_service.outbox`, and the helper
  `last_email_token(to, kind)` reads the token from there ([tests/helpers.py](../backend/tests/helpers.py)).
- A **password reset also verifies the email** (proving inbox control is the same proof). See Chapter 13.

### J. Common mistakes

- Using a JWT as the verification token. It can't be made single-use without server state anyway.
- Storing the raw token, so a DB read gives account takeover.
- Using `GET /verify?token=` that changes state. Link scanners in email clients would "click" it.
  Here the SPA page makes a POST.

### K. Security notes

- 256-bit random tokens can't be brute-forced; rate limits add a second layer.
- The resend flow leaks nothing (always 202), and per-email limits stop inbox flooding.

### L. Interview answer

> "We email a 256-bit random token and store only its SHA-256 with a 30-minute expiry. Consuming
> it locks the row with SELECT FOR UPDATE, so concurrent clicks have exactly one winner, and it
> is single-use. Resending invalidates older links and always returns the same generic 202."

### M. Key takeaways

- Hash + expiry + single use + row lock.
- The same error for every failure.
- State-changing actions happen on POST, never GET.

---

## Chapter 9 — Login

### A. What is it?

Exchanging credentials (email + password, and optionally an organisation slug) for a session.

### B. Why is it subtle?

Login is the most attacked endpoint: credential stuffing, brute force, enumeration and timing
attacks. A multi-tenant user also has to choose *which* organisation they're logging into.

### C. Core concept: three possible outcomes

`POST /auth/login` returns `200` with a `status` field:

| `status` | Meaning | Next step |
|---|---|---|
| `authenticated` | Tokens issued | Use the access token |
| `mfa_required` | Password OK, MFA on | Send `mfa_token` + code to `/auth/login/mfa` |
| `tenant_selection_required` | Member of several orgs | Repeat login with `tenant_slug` |

### D. How it works here

1. Two rate limits: **per IP** (100 / 15 min) and **per IP+email** (5 / 15 min). The email part
   is a truncated SHA-256 so raw emails never appear in Redis keys.
2. Look up the user by normalised email.
3. Unknown email → run a **dummy Argon2 verify** (equal timing) → generic 401.
4. Wrong password → generic 401 + audit `auth.login_failed` (`bad_password`).
5. *Only after the password is proven* can specific messages appear: unverified → 403 "Email address not verified."
6. Find active memberships in active tenants (system context: cross-tenant read of *your own* memberships).
7. Filter by `tenant_slug` if given. Zero left → generic 401. More than one → tenant selection.
8. MFA enabled → return a 5-minute `mfa_challenge` JWT instead of tokens.
9. Otherwise issue a session (access + refresh), record a successful attempt and audit.
10. The endpoint **resets the per-account counter** after success.

Every failed attempt is written to `login_attempts` (`email`, `ip_address`, `failure_reason`).

### E. Diagram

```
POST /auth/login {email, password, tenant_slug?}
  │
  ├─ rl:login-ip:{ip} ≤100/15m      ├─ rl:login:{ip}:{sha256(email)[:24]} ≤5/15m
  ▼
user = SELECT users WHERE email=lower(email)
  │
  ├─ None ──────────────► dummy_password_check ─► 401 "Invalid email, password, or organization."
  ├─ bad password ──────► audit login_failed ──► 401 (same message)
  ├─ inactive ──────────────────────────────────► 401 (same message)
  ├─ unverified ────────────────────────────────► 403 "Email address not verified."
  ▼
memberships = active memberships in active tenants (filter by slug)
  ├─ 0 ─────────────────────────────────────────► 401 (same message)
  ├─ >1 ────────────────────────────────────────► 200 {status:"tenant_selection_required", tenants:[…]}
  ▼ exactly 1
  ├─ mfa_enabled ───────────────────────────────► 200 {status:"mfa_required", mfa_token}
  ▼
issue_session ─► 200 {status:"authenticated", access_token, refresh_token?, expires_in:900}
                 (refresh_token in body for API clients, or HttpOnly cookie for browsers)
```

### F. Actual code

[auth_service.login](../backend/app/services/auth_service.py#L243-L291):

```python
async def login(
    db: AsyncSession, *, email: str, password: str, tenant_slug: str | None, meta: RequestMeta
) -> IssuedTokens | MfaChallenge | TenantSelection:
    normalized_email = email.strip().lower()
    user = (await db.execute(select(User).where(User.email == normalized_email))).scalar_one_or_none()

    async def fail(reason: str, user_id=None, detail=GENERIC_LOGIN_ERROR, code=401):
        await record_login_attempt(db, normalized_email, meta, False, reason)
        if user_id:
            await record_audit_event(
                db, "auth.login_failed", user_id=user_id, meta=meta, details={"reason": reason}
            )
        await db.commit()
        raise DomainError(detail, status_code=code)

    if user is None:
        dummy_password_check(password)  # equalise timing
        await fail("unknown_email")
    if not verify_password(password, user.password_hash):
        await fail("bad_password", user.id)
    # From here the password is proven, so specific messages do not enable enumeration.
    if not user.is_active:
        await fail("user_inactive", user.id)
    if not user.is_email_verified:
        await fail("email_unverified", user.id, "Email address not verified.", 403)

    memberships = await _active_memberships(db, user.id)
    if tenant_slug:
        slug = tenant_slug.strip().lower()
        memberships = [m for m in memberships if m[0].slug == slug]
    if not memberships:
        await fail("no_active_membership", user.id)
    if len(memberships) > 1:
        await db.commit()
        return TenantSelection([{"slug": t.slug, "name": t.name, "role": r.name} for t, _, r in memberships])

    tenant, _, role = memberships[0]
    if user.mfa_enabled:
        await record_audit_event(
            db, "auth.mfa_challenge_issued", user_id=user.id, tenant_id=tenant.id, meta=meta
        )
        await db.commit()
        return MfaChallenge(create_mfa_challenge_token(user.id, tenant.id))

    tokens = await issue_session(db, user, tenant, role, meta)
    await record_login_attempt(db, normalized_email, meta, True)
    await record_audit_event(db, "auth.login_succeeded", user_id=user.id, tenant_id=tenant.id, meta=meta)
    await db.commit()
    return tokens
```

The endpoint adds the rate limits ([endpoints/auth.py](../backend/app/api/v1/endpoints/auth.py#L105-L128)):

```python
    ip = client_ip(request)
    account_key = f"login:{ip}:{_email_key(payload.email)}"
    await enforce_rate_limit(request, f"login-ip:{ip}", settings.RATE_LIMIT_LOGIN_PER_IP, 900)
    await enforce_rate_limit(request, account_key, settings.RATE_LIMIT_LOGIN_PER_ACCOUNT, 900)
    result = await auth_service.login(...)
    await reset_rate_limit(request, account_key)  # password was correct
```

### G. Line by line

- `fail(...)` is a closure: it records the attempt, audits only when a user exists, **commits**
  (so the failure is persisted even though we then raise), and raises `DomainError` → JSON.
- `dummy_password_check`: equal-cost Argon2 verification against a random hash.
- The comment *"From here the password is proven"* is the key insight: revealing "not verified"
  to someone who knows the password is harmless.
- `_active_memberships` calls `set_system_context`, because a login has no tenant yet.
- `TenantSelection` returns slugs and role names only to someone who proved the password.
- The MFA challenge token is a JWT with `type="mfa_challenge"`. It **cannot** be used as an
  access token, because `decode_token` checks `type`.
- `reset_rate_limit` only runs if `login()` didn't raise, i.e. the password was correct.
  A real user who mistyped 4 times isn't locked out after they succeed.

### H. Practical example

```http
POST /api/v1/auth/login
X-Token-Transport: cookie
{"email":"alice@example.com","password":"<password>"}
```

```http
HTTP/1.1 200 OK
Set-Cookie: refresh_token=<opaque>; HttpOnly; Max-Age=604800; Path=/api/v1/auth; SameSite=strict
Set-Cookie: csrf_token=<random>; Max-Age=604800; Path=/; SameSite=strict
{"status":"authenticated","access_token":"eyJhbGciOiJIUzI1NiIs…","token_type":"bearer","expires_in":900}
```

Without the `X-Token-Transport: cookie` header (a CLI client), `refresh_token` is in the JSON body instead.

### I. Behind the scenes

The 5-per-15-minutes key is per **IP + email**, not per email alone. An attacker can't lock a
victim out from another IP, but a distributed attack across many IPs is only slowed by the
per-IP cap. ⚠️ There is no account-wide lockout or progressive delay. That is a deliberate
trade-off (lockouts enable denial of service), but worth knowing.

### J. Common mistakes

- "User not found" vs "Wrong password" messages.
- Returning early for unknown users (timing leak).
- Rate limiting only by IP (botnets) or only by account (victim lockout).
- Issuing tokens before checking MFA.
- Choosing the tenant from a client-supplied header on every request instead of binding it into the token.

### K. Security notes

| Threat | Defence |
|---|---|
| Enumeration | Generic message, dummy hash, same status for unknown, bad and inactive |
| Brute force | 5 / 15 min per IP+account, 100 / 15 min per IP |
| Credential stuffing | Same limits + optional MFA. ⚠️ no breached-password check |
| Inactive tenant/user | Excluded from `_active_memberships` / checked explicitly |
| Forensics | `login_attempts` + `audit_logs` rows |

### L. Interview answer

> "Login normalises the email, runs Argon2id verification, and uses a dummy hash for unknown
> users so the timing doesn't leak existence. All pre-password failures share one generic 401.
> It's rate-limited per IP and per IP-plus-email-hash, and a success resets the account counter.
> It returns one of three states: authenticated, MFA required with a short-lived challenge JWT,
> or tenant selection if the user belongs to several organisations."

### M. Key takeaways

- Generic errors until the password is proven.
- Two rate-limit dimensions.
- Three explicit login outcomes.

---

## Chapter 10 — JWT access tokens

### A. What is it?

A **JSON Web Token**: `base64url(header).base64url(payload).signature`. Anyone can read the
payload; only the server (which holds the secret) can create a valid signature.

### B. Why use one?

Every API call must be authenticated. A JWT is **self-contained**: the server verifies the
signature and expiry without a DB lookup to check *the token*. (This project still loads the
user and permissions from the DB on each request; see "Behind the scenes".)

### C. Core concept: short-lived bearer credentials

- **Short** (15 min): a stolen token is useful only briefly.
- **Bearer**: whoever holds it can use it, so keep it out of `localStorage`.
- **Not the source of authorization**: the `role` claim is informational only.

### D. How it works here

Claims in an access token ([security.py](../backend/app/core/security.py#L61-L79)):

| Claim | Example | Purpose |
|---|---|---|
| `sub` | user UUID | Who |
| `tid` | tenant UUID | Which organisation this session is for |
| `role` | `"Admin"` | **Display only**. Never used for authorization |
| `type` | `"access"` | Prevents using an MFA challenge token as an access token |
| `jti` | random UUID | Unique ID, used for single-token revocation |
| `iss` / `aud` | `saas-auth-api` / `saas-api` | Issuer/audience binding |
| `iat` / `exp` | timestamps | Issued-at (used by "logout all") / expiry (15 min) |

### E. Diagram: validating a token

```
Authorization: Bearer h.p.s
        │
        ▼ jwt.decode(algorithms=[HS256], issuer, audience, require=[sub,tid,role,type,jti,iss,aud,iat,exp])
        │   ├─ bad signature / alg none / expired / wrong iss|aud / missing claim → 401
        ▼
   payload.type == "access"?  ── no → 401
        ▼
   sub and tid are valid UUIDs? ── no → 401
        ▼
   Redis: revoked:jti:{jti} exists?             ── yes → 401 "Token has been revoked."
   Redis: revoked:user:{sub} > payload.iat?     ── yes → 401
        ▼
   DB: user exists, active, verified?           ── no → 401
        ▼
   DB: active membership in tid, tenant active? ── no → 403
        ▼
   permissions = role_permissions for that role (from the DB, never from the token)
```

### F. Actual code

[security.py](../backend/app/core/security.py#L89-L113):

```python
_REQUIRED = {
    "access": ["sub", "tid", "role", "type", "jti", "iss", "aud", "iat", "exp"],
    "mfa_challenge": ["sub", "tid", "type", "jti", "iss", "aud", "iat", "exp"],
}


def decode_token(token: str, expected_type: TokenType = "access") -> dict:
    """Decode and fully validate a JWT. Raises ``jwt.InvalidTokenError``."""
    payload = jwt.decode(
        token,
        settings.JWT_SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],  # pinned: no alg confusion / "none"
        issuer=settings.JWT_ISSUER,
        audience=settings.JWT_AUDIENCE,
        options={"require": _REQUIRED[expected_type]},
    )
    if payload.get("type") != expected_type:
        raise jwt.InvalidTokenError("Unexpected token type")
    uuid.UUID(payload["sub"])
    uuid.UUID(payload["tid"])
    return payload
```

And the dependency that runs it ([deps.py](../backend/app/api/deps.py#L46-L58)):

```python
async def get_token_payload(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict:
    if credentials is None:
        raise _unauthorized()
    try:
        payload = decode_access_token(credentials.credentials)
    except jwt.InvalidTokenError:
        raise _unauthorized("Invalid or expired access token.") from None
    if await is_access_token_revoked(get_redis(request), payload):
        raise _unauthorized("Token has been revoked.")
    return payload
```

### G. Line by line

- `algorithms=[settings.JWT_ALGORITHM]`: **pinned**. A token with `"alg":"none"` or a different
  algorithm is rejected. Tested by [`test_alg_none_rejected`](../backend/tests/unit/test_security.py#L48).
- `issuer` / `audience`: a token minted for another service with the same secret is rejected.
- `options={"require": …}`: a token missing any claim is invalid.
- `type` check: an MFA challenge token (issued *before* the second factor) can't be used as an
  access token. Tested by [`test_mfa_challenge_token_cannot_be_used_as_access_token`](../backend/tests/unit/test_security.py#L81).
- `uuid.UUID(payload["sub"])`: raises `ValueError` if malformed, which stops junk reaching queries.
- `HTTPBearer(auto_error=False)`: we raise our own 401 with `WWW-Authenticate: Bearer`.
- `is_access_token_revoked`: makes "stateless" tokens revocable (Chapter 12).

### H. Practical example: a decoded payload

```json
{
  "sub": "6f0c…-…", "tid": "a3d9…-…", "role": "Admin", "type": "access",
  "jti": "1b7e…-…", "iss": "saas-auth-api", "aud": "saas-api",
  "iat": 1765900000, "exp": 1765900900
}
```

`exp - iat = 900` seconds = 15 minutes. If an admin demotes this user to Member at `iat + 60`,
the very next request already gets Member permissions, because permissions come from the DB.

### I. Behind the scenes

The JWT saves a lookup of a *session table*, but `get_auth_context` still runs about four small
queries per request (user, tenant+membership+role, permissions). That is the price of
**instant permission changes and instant suspension**, and the project deliberately pays it.

### J. Common mistakes

- `jwt.decode(token, key)` without `algorithms=` (older libraries accepted `none`).
- Authorising from the `role` claim.
- Long-lived access tokens (days).
- Storing JWTs in `localStorage` (readable by any XSS).
- Not distinguishing token types.

### K. Security notes

- The secret must be ≥ 32 chars in production (enforced at startup in [config.py](../backend/app/core/config.py#L77-L88)).
- ⚠️ No key rotation (`kid` header, multiple active keys). **Not implemented**; rotating
  `JWT_SECRET_KEY` today invalidates every access token (and MFA challenge) at once.
  Refresh tokens are opaque, so they survive the change.

### L. Interview answer

> "Access tokens are 15-minute HS256 JWTs with sub, tid, type, jti, iss, aud, iat and exp. We pin
> the algorithm, require every claim and check the type, so a pre-MFA challenge token can't be
> used. We never authorise from the role claim: on each request we re-load the membership and
> permissions from the database, which makes role changes and suspensions effective immediately.
> For instant logout we keep a Redis denylist by jti plus a per-user 'revoked before' timestamp."

### M. Key takeaways

- Short, pinned, typed, fully-claimed.
- Permissions come from the DB, not the token.
- Revocation is possible via Redis (jti and the per-user cutoff).

---

## Chapter 11 — Refresh tokens and rotation

> This is the most important (and most asked-about) chapter. Take it slowly.

### A. What is it?

A **refresh token** is a long-lived credential (7 days here) whose *only* job is to get a new
access token. In this project it is **opaque**: a 64-character random string (`token_urlsafe(48)`)
with no meaning, not a JWT. The server stores only its SHA-256.

**Rotation** means every refresh **consumes** the old refresh token and returns a **new** one.

### B. Why do we need it?

Short access tokens are safer but would force a login every 15 minutes. Refresh tokens give
"stay signed in for a week" without long-lived access tokens. But a long-lived token is a juicy
target, so we need to:

1. be able to **revoke** it (it's in the DB, unlike a JWT),
2. **detect theft**: if a stolen token is used, notice and kill the session,
3. **survive races**: two browser tabs refreshing at the same moment must not log the user out.

### C. Core concept: token families and reuse detection

Each login starts a **family** (a `family_id` UUID). Each rotation adds a link to the chain:

```
login            refresh #1         refresh #2
  R1  ──────────►   R2   ──────────►   R3        (all share family_id = F)
revoked_at=t1     revoked_at=t2      active
replaced_by=R2    replaced_by=R3
```

**Key insight:** at any time only the *newest* token in a family is valid. If anyone presents an
**older, already-rotated** token, then either:
- the legitimate client is replaying an old token (a bug or race), **or**
- an attacker stole it and is using it after (or before) the real client.

The server can't tell which, so it **revokes the whole family**. Both the attacker *and* the
victim lose the session. The victim simply logs in again; the attacker is locked out. This is the
"refresh token rotation with reuse detection" pattern recommended by the OAuth 2.0 Security Best
Current Practice.

**Grace window (5 s):** if the old token was rotated *within the last 5 seconds*
(`REFRESH_REUSE_GRACE_SECONDS`), the request is rejected with 401 but the family is **not**
revoked. That covers two tabs or a retry racing each other.

### D. How it works here, step by step

`POST /api/v1/auth/refresh` ([endpoint](../backend/app/api/v1/endpoints/auth.py#L172-L184)):

1. Rate limit: 120 / minute per IP.
2. Get the raw token: from the JSON body (API clients) **or** the HttpOnly cookie (browsers). The
   cookie path **requires** a matching `X-CSRF-Token` header (double-submit) or it returns 403.
3. `refresh_session` ([service](../backend/app/services/auth_service.py#L352-L417)):
   1. System context (the endpoint has no tenant yet; the membership join below reads RLS-protected tables).
   2. `SELECT … WHERE token_hash = sha256(raw) FOR UPDATE` **locks the row**.
   3. Not found → 401 "Invalid refresh token."
   4. Already revoked:
      - rotated less than 5 s ago → 401, family untouched;
      - otherwise → **revoke the family**, audit `auth.refresh_token_reuse_detected`, 401.
   5. Expired → mark revoked, 401.
   6. Re-check that the user is active and verified, the tenant is active, and the membership is
      active. If anything fails, revoke the family and return 401. *(A removed member can't refresh.)*
   7. Issue a new session **in the same family** (new refresh row R(n+1) + new access JWT).
   8. Mark the old row `revoked_at = now`, `replaced_by_id = R(n+1).id`.
   9. Commit (releases the lock).
4. Return the new access token. The new refresh token goes in the body or in the cookie (the CSRF cookie is re-issued too).

### E. Diagrams

**E1. The happy path, with DB state**

```
Client                          API                                   refresh_tokens table
  │ login                        │                                     id │fam│revoked_at│replaced_by
  │─────────────────────────────►│ INSERT R1(fam=F)                    R1 │ F │   null   │  null
  │◄── access A1 + refresh R1 ───│
  │                              │
  │ … 15 min later, A1 expired …
  │ POST /refresh (R1)           │
  │─────────────────────────────►│ SELECT R1 FOR UPDATE (lock)
  │                              │ R1 active, not expired; membership OK
  │                              │ INSERT R2(fam=F)                    R2 │ F │   null   │  null
  │                              │ UPDATE R1 revoked_at=t1,            R1 │ F │   t1     │  R2
  │                              │            replaced_by=R2
  │                              │ COMMIT
  │◄── access A2 + refresh R2 ───│
```

**E2. Theft and reuse detection (the R1 → R2 example)**

```
 Victim (browser)            Attacker (stole R1)             API / DB
       │                            │
  t=0  │ login → R1                 │                        R1 active (fam F)
  t=10m│ refresh(R1) ───────────────────────────────────────► R1 revoked(t1), R2 active
       │◄── R2                      │
  t=20m│                            │ refresh(R1) ──────────► R1 is revoked, t1 was 10 min ago
       │                            │                         (> 5 s grace) ⇒ REUSE DETECTED
       │                            │                         UPDATE refresh_tokens
       │                            │                           SET revoked_at=now
       │                            │                           WHERE family_id=F AND revoked_at IS NULL
       │                            │                         → R2 revoked too
       │                            │                         audit auth.refresh_token_reuse_detected
       │                            │◄── 401                  COMMIT
  t=25m│ refresh(R2) ───────────────────────────────────────► R2 revoked, replaced_by = null
       │                                                       → not "rotated recently" ⇒ revoke family
       │◄── 401 → SPA shows login                              (nothing left to revoke) → 401
```

> If the **attacker refreshes first**, the roles swap: the attacker gets R2, and the victim's
> later use of R1 triggers detection and kills R2. Either way the stolen session dies at the
> **first collision**.

**E3. The grace window (two tabs)**

```
Tab A ── refresh(R1) ─► lock R1 … rotate → R2 … COMMIT (t1)
Tab B ── refresh(R1) ─► waits on lock ……………………… R1 revoked at t1, replaced_by=R2,
                                                     now - t1 < 5 s ⇒ 401, family NOT revoked
```

In the SPA this race is rare in the first place, because one tab's requests share a single refresh promise (see I below).

**E4. DB state for one family over time**

| Time | Event | R1 | R2 | R3 |
|---|---|---|---|---|
| t0 | login | active | – | – |
| t1 | refresh(R1) | revoked t1, →R2 | active | – |
| t2 | refresh(R2) | revoked t1, →R2 | revoked t2, →R3 | active |
| t3 | **refresh(R1) again** (theft) | unchanged | unchanged | **revoked t3** |
| t4 | refresh(R3) | — | — | 401 (revoked, no replacement; the family revoke is a no-op) |

### F. Actual code

[auth_service.refresh_session](../backend/app/services/auth_service.py#L352-L417):

```python
async def refresh_session(db: AsyncSession, raw_refresh_token: str, meta: RequestMeta) -> IssuedTokens:
    """Rotate a refresh token. Exactly one concurrent caller can win (row lock)."""
    await set_system_context(db)
    token = (
        await db.execute(
            select(RefreshToken)
            .where(RefreshToken.token_hash == hash_token(raw_refresh_token))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if token is None:
        raise AuthenticationError("Invalid refresh token.")

    now = _now()
    if token.revoked_at is not None:
        rotated_recently = token.replaced_by_id is not None and token.revoked_at > now - timedelta(
            seconds=settings.REFRESH_REUSE_GRACE_SECONDS
        )
        if not rotated_recently:
            # Confirmed reuse of a consumed token: assume theft, kill the whole family.
            await _revoke_family(db, token.family_id)
            await record_audit_event(
                db,
                "auth.refresh_token_reuse_detected",
                user_id=token.user_id,
                tenant_id=token.tenant_id,
                meta=meta,
                details={"family_id": str(token.family_id)},
            )
            await db.commit()
        raise AuthenticationError("Refresh token is invalid or expired.")

    if token.expires_at <= now:
        token.revoked_at = now
        await db.commit()
        raise AuthenticationError("Refresh token is invalid or expired.")

    row = (
        await db.execute(
            select(User, Tenant, Role)
            .join(TenantMembership, TenantMembership.user_id == User.id)
            .join(Tenant, Tenant.id == TenantMembership.tenant_id)
            .join(Role, Role.id == TenantMembership.role_id)
            .where(
                User.id == token.user_id,
                Tenant.id == token.tenant_id,
                TenantMembership.status == "active",
            )
        )
    ).one_or_none()
    if row is None or not row[0].is_active or not row[0].is_email_verified or not row[1].is_active:
        await _revoke_family(db, token.family_id)
        await db.commit()
        raise AuthenticationError("Refresh token is invalid or expired.")

    user, tenant, role = row
    issued = await issue_session(db, user, tenant, role, meta, family_id=token.family_id)
    new_id = (
        await db.execute(
            select(RefreshToken.id).where(RefreshToken.token_hash == hash_token(issued.refresh_token))
        )
    ).scalar_one()
    token.revoked_at = now
    token.replaced_by_id = new_id
    await db.commit()
    return issued
```

`_revoke_family` ([L140-L145](../backend/app/services/auth_service.py#L140-L145)):

```python
async def _revoke_family(db: AsyncSession, family_id: uuid.UUID) -> None:
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
```

### G. Line by line

| Line(s) | Explanation |
|---|---|
| `set_system_context(db)` | The refresh endpoint has no access token and so no tenant. Enables the cross-tenant read needed for the membership/role join (those tables are RLS-protected) |
| `token_hash == hash_token(raw)` | Lookup by SHA-256. The raw token was never stored |
| `.with_for_update()` | **Row lock.** Of N concurrent requests with the same token, one proceeds; the others wait, then see `revoked_at` set. Proven by [`test_concurrent_refresh_yields_single_rotation`](../backend/tests/integration/test_auth_flows.py#L175): 4 parallel refreshes → exactly one 200 |
| `token.revoked_at is not None` | The token was rotated, logged out or revoked earlier |
| `rotated_recently = replaced_by_id is not None and revoked_at > now - 5s` | Grace only applies to *rotation* (`replaced_by_id` set), not to logout or revocation, and only for 5 s |
| `if not rotated_recently: _revoke_family(...)` | Reuse ⇒ kill every still-active token in the family |
| `await db.commit()` inside the branch | Persist the revocation **before** raising. Otherwise the session would close without committing and the revocation would be lost |
| `raise AuthenticationError(...)` | The same message for grace-window rejections and real reuse, so attackers learn nothing |
| `token.expires_at <= now` | Per-token 7-day expiry. ⚠️ Each rotation creates a token with a **fresh** 7-day expiry (`issue_session`), so an active session can be extended indefinitely. There is **no absolute family lifetime cap**. That is common practice, but worth stating |
| Membership re-check | Suspending, removing or disabling a user or tenant stops refresh immediately. Tests: `test_7_removed_member_loses_access`, `test_8_disabled_user_loses_access`, `test_9_disabled_tenant_loses_access` |
| `issue_session(..., family_id=token.family_id)` | The new token joins the same family |
| `new_id = SELECT id WHERE token_hash = …` | Finds the new row's ID for `replaced_by_id` (the chain pointer) |
| `token.revoked_at = now; token.replaced_by_id = new_id` | Consume the old token |
| `commit()` | Atomic: either the old token is consumed *and* the new one exists, or neither |

### H. Practical example (API client, no cookies)

```bash
# 1) login → R1
curl -s -X POST localhost:8000/api/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"alice@example.com","password":"<password>"}'
# → {"status":"authenticated","access_token":"A1…","refresh_token":"R1…","token_type":"bearer","expires_in":900}

# 2) refresh with R1 → R2
curl -s -X POST localhost:8000/api/v1/auth/refresh -H 'Content-Type: application/json' -d '{"refresh_token":"R1…"}'
# → {"access_token":"A2…","refresh_token":"R2…","token_type":"bearer","expires_in":900}

# 3) replay R1 (simulated theft, > 5 s later) → 401, and R2 is now dead too
curl -s -X POST localhost:8000/api/v1/auth/refresh -H 'Content-Type: application/json' -d '{"refresh_token":"R1…"}'
# → 401 {"detail":"Refresh token is invalid or expired."}
curl -s -X POST localhost:8000/api/v1/auth/refresh -H 'Content-Type: application/json' -d '{"refresh_token":"R2…"}'
# → 401
```

This exact scenario is the test
[`test_refresh_rotation_replay_and_family_revocation`](../backend/tests/integration/test_auth_flows.py#L141).
Tests set the grace window to 0 in [conftest.py](../backend/tests/conftest.py#L41), and
[`test_refresh_grace_window_does_not_kill_family`](../backend/tests/integration/test_auth_flows.py#L164)
re-enables it to prove the grace path.

### I. Behind the scenes

**Browser transport (cookies + CSRF)**, from [cookies.py](../backend/app/api/cookies.py#L51-L62):

```python
def refresh_token_from(request: Request, body_token: str | None) -> tuple[str | None, bool]:
    """Return (refresh_token, came_from_cookie). Enforces CSRF for the cookie path."""
    if body_token:
        return body_token, False
    cookie = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    if not cookie:
        return None, False
    csrf_cookie = request.cookies.get(settings.CSRF_COOKIE_NAME, "")
    csrf_header = request.headers.get("x-csrf-token", "")
    if not csrf_cookie or not csrf_header or not constant_time_equals(csrf_cookie, csrf_header):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "CSRF validation failed.")
    return cookie, True
```

| Cookie | HttpOnly | Path | SameSite | Purpose |
|---|---|---|---|---|
| `refresh_token` | **yes** (JS can't read it) | `/api/v1/auth` (sent only to auth endpoints) | Strict | The refresh token |
| `csrf_token` | no (JS must read it) | `/` | Strict | Double-submit value echoed in `X-CSRF-Token` |

Both get `Secure` when `COOKIE_SECURE=true`, which is mandatory in production. Why SameSite=Strict
**and** CSRF? Defence-in-depth: SameSite blocks cross-site requests in modern browsers, and the
double-submit token additionally covers same-site attackers (e.g. a compromised sibling subdomain)
and older browsers. Proven by [`test_cookie_transport_and_csrf`](../backend/tests/integration/test_auth_flows.py#L284).

**Frontend single-flight refresh**, from [frontend/src/lib/api.ts](../frontend/src/lib/api.ts#L53-L71):

```ts
export function refreshAccessToken(): Promise<string | null> {
  if (!refreshInFlight) {
    refreshInFlight = api
      .post<{ access_token: string }>("/auth/refresh", undefined, { _skipAuthRetry: true } as AxiosRequestConfig)
      .then((r) => {
        accessToken = r.data.access_token;
        return accessToken;
      })
      .catch(() => {
        accessToken = null;
        return null;
      })
      .finally(() => {
        refreshInFlight = null;
      });
  }
  return refreshInFlight;
}
```

When the access token expires, a dashboard page may fire 5 requests that all get 401. Without
single-flight they would each call `/auth/refresh` with the same cookie: one would win and the
rest would present an already-rotated token (401s inside the grace window, or a family wipe
outside it). With single-flight, **all of them await the same promise**, then each retries once
with the new token:

```
req1 401 ─┐
req2 401 ─┼─► refreshAccessToken() ── one POST /auth/refresh ──► new access token
req3 401 ─┘         ▲ (same promise returned to all)             │
                    └────────────── all three retry with Bearer <new> ◄┘
```

The axios response interceptor ([api.ts L87-L110](../frontend/src/lib/api.ts#L87-L110)) refuses
to retry the public auth endpoints (there a 401 means "bad credentials") and marks each request
`_retried`, so it retries **once**. If the refresh fails it calls `onSessionExpired`, which clears
state so the route guards send the user to login.

**Redis is not involved in refresh-token state.** Families live in PostgreSQL; Redis is only used
for the refresh *rate limit*.

### J. Common mistakes

1. **Not rotating.** A stolen refresh token works for 7 days, unnoticed.
2. **Rotating without reuse detection.** The attacker and the victim both keep getting tokens.
3. **No row lock.** Two concurrent refreshes both "win", forking the family (two valid tokens).
4. **No grace window.** Normal multi-tab use triggers "theft" and logs users out at random.
5. **Raising before committing the family revocation.** The revocation is lost.
6. **Storing the refresh token in `localStorage`.** One XSS steals a 7-day credential.
7. **Making the refresh token a JWT.** You still need server state to rotate or revoke it, so you get the complexity without the benefit.
8. **No CSRF protection on a cookie-authenticated refresh endpoint.**

### K. Security notes

| Threat | Defence in this code |
|---|---|
| Token theft from the DB | Only SHA-256 stored |
| Theft from the browser via XSS | HttpOnly cookie: JS never sees it. ⚠️ XSS can still *use* the session while the page is open (same-origin calls). HttpOnly prevents exfiltration, not misuse |
| Replay of a stolen token | Rotation + reuse detection → family revoked + audit event |
| Race conditions | `SELECT … FOR UPDATE` |
| CSRF on refresh/logout | SameSite=Strict + double-submit token compared in constant time |
| Removed or suspended user | Membership re-checked on every refresh |
| Unlimited sliding sessions | ⚠️ No absolute family cap (not implemented) |

### L. Interview answer

> "Refresh tokens are opaque 64-character random strings; we store only their SHA-256. Every
> refresh rotates: in one transaction we lock the row with SELECT FOR UPDATE, issue a new token in
> the same family, and mark the old one revoked with a replaced_by pointer. If a token that was
> already rotated shows up again after a five-second grace window, we treat it as theft, revoke
> the entire family and write an audit event, so the attacker and the victim both lose the session
> and the victim just signs in again. The grace window, plus a single-flight refresh on the
> frontend, stops normal multi-tab use from causing false alarms. Browsers get the token in an
> HttpOnly SameSite=Strict cookie scoped to /api/v1/auth, protected by a double-submit CSRF token."

### M. Key takeaways

- Opaque + hashed + rotated + family-tracked.
- Reuse of a consumed token ⇒ revoke the family (theft detection).
- A row lock gives exactly one winner, and a 5 s grace stops multi-tab false alarms.
- The frontend refreshes once (single-flight) and retries each request once.

➡️ All the sequence diagrams in one place: [AUTHENTICATION_FLOW.md](AUTHENTICATION_FLOW.md)

---

## Chapter 12 — Logout and session management

### A. What is it?

Ending sessions: on this device (logout), on one specific other device (revoke session), or everywhere (logout all).

### B. Why?

JWTs are valid until `exp`. A "logout" that only deletes the token in the client leaves a working
token behind, for example in a stolen laptop's memory or a proxy log.

### C. Core concept: revoke both halves

| Credential | Where its state lives | How it's revoked |
|---|---|---|
| Refresh token | PostgreSQL row | `revoked_at = now` for the whole family |
| Access token (one) | nowhere (stateless) | Redis `revoked:jti:{jti}`, TTL = remaining lifetime |
| All of a user's access tokens | nowhere | Redis `revoked:user:{id}` = now; any token with an earlier `iat` is rejected |

### D. How it works here

| Endpoint | Auth needed | Effect |
|---|---|---|
| `POST /auth/logout` | none (token in body or cookie) | Revokes the presented refresh token's **family**; if a Bearer token is sent, denylists its `jti`; clears cookies |
| `POST /auth/logout-all` | access token | Revokes **all** the user's refresh tokens + sets the per-user cutoff; clears cookies |
| `GET /auth/sessions` | access token | Lists active refresh tokens (one per family), and flags the `current` one by matching the cookie |
| `DELETE /auth/sessions/{family_id}` | access token | Revokes that family (404 if it isn't yours) |

Password change and reset also call `revoke_all_for_user` (Chapter 13).

### E. Diagram

```
POST /auth/logout  (cookie R + CSRF header, Bearer A)
  │
  ├─ refresh_token_from → R (CSRF checked)
  ├─ auth_service.logout: SELECT R FOR UPDATE → _revoke_family(F) → audit auth.logout
  ├─ decode A → Redis SET revoked:jti:{A.jti} "1" EX (A.exp - now)
  └─ clear_auth_cookies → 200 "Logged out successfully."

POST /auth/logout-all (Bearer A)
  ├─ UPDATE refresh_tokens SET revoked_at=now WHERE user_id=U AND revoked_at IS NULL
  ├─ Redis SET revoked:user:{U} <now epoch> EX 960   (15 min + 60 s)
  └─ every access token of U with iat < cutoff is rejected from now on
```

### F. Actual code

[token_store.py](../backend/app/core/token_store.py#L28-L57):

```python
async def revoke_jti(redis: Redis | None, jti: str, exp: int) -> None:
    if redis is None:
        return
    ttl = max(int(exp - time.time()), 1)
    try:
        await redis.set(f"revoked:jti:{jti}", "1", ex=ttl)
    except Exception as exc:
        _unavailable(exc)


async def revoke_all_for_user(redis: Redis | None, user_id: str) -> None:
    if redis is None:
        return
    try:
        await redis.set(f"revoked:user:{user_id}", str(int(time.time())), ex=_ACCESS_TTL)
    except Exception as exc:
        _unavailable(exc)


async def is_access_token_revoked(redis: Redis | None, payload: dict) -> bool:
    if redis is None:
        return False
    try:
        if await redis.exists(f"revoked:jti:{payload['jti']}"):
            return True
        cutoff = await redis.get(f"revoked:user:{payload['sub']}")
        return bool(cutoff and int(payload["iat"]) < int(cutoff))
    except Exception as exc:
        _unavailable(exc)
        return False
```

### G. Line by line

- `ttl = exp - now`: the denylist entry disappears exactly when the token would have expired anyway, so Redis never grows unbounded.
- `_ACCESS_TTL = 15 min + 60 s`: after that, every pre-cutoff token has expired, so the key can go.
- `int(payload["iat"]) < int(cutoff)`: strict `<`. A token issued in the **same second** as the
  cutoff survives. `change_password` relies on this: it sets the cutoff and then immediately
  issues a fresh token for the caller.
- `_unavailable(exc)`: in production a Redis failure → 503 (fail closed); in development a warning (fail open).
- `if redis is None: return False`: with no Redis client at all, revocation checks are skipped. That's only acceptable in local development.

### H. Practical example

Alice is signed in on a laptop (family F1) and a phone (F2). She loses the phone.
1. On the laptop, Security → Sessions shows two rows; the laptop row is marked as current.
2. She clicks "Revoke" on the phone row → `DELETE /auth/sessions/F2` → F2's refresh token is dead.
3. The phone's *access token* still works for up to 15 minutes. For an instant kill she uses
   **"Sign out everywhere"** (logout-all), which also sets the per-user cutoff.

### I. Behind the scenes

- `list_sessions` reports `last_active_at` = the **creation time of the family's newest refresh
  token** (i.e. the last refresh), not the last API call
  ([auth_service.list_sessions](../backend/app/services/auth_service.py#L443-L465)).
- The `current` flag comes only from the **cookie**. API clients that send the refresh token in
  the body see `current: false` everywhere.
- `logout` doesn't require a valid access token, so a client with an expired token can still log out.

### J. Common mistakes

- Client-only logout.
- A denylist with no TTL (Redis fills up forever).
- Revoking one refresh token instead of its family (the attacker's branch stays alive).
- Forgetting to clear the cookies.

### K. Security notes

- ⚠️ Revoking one session (`DELETE /auth/sessions/{id}`) revokes the refresh family but does
  **not** denylist that device's current access token (the server doesn't know its `jti`). It
  stays valid for up to 15 minutes. Logout-all does cover it.
- Session metadata (IP, User-Agent) is display-only and never used for auth decisions (a comment in [models/refresh_token.py](../backend/app/models/refresh_token.py) says so).

### L. Interview answer

> "Logout revokes the refresh-token family in Postgres and puts the presented access token's jti
> on a Redis denylist whose TTL is the token's remaining life. 'Sign out everywhere' revokes all
> refresh tokens and stores a per-user cutoff timestamp in Redis, so any access token issued
> before it is rejected. Users can also list their sessions by device and revoke them one at a time."

### M. Key takeaways

- Revoke **both** the refresh family and the access token.
- A denylist with TTL = remaining token life.
- The per-user cutoff gives instant global logout.

---

## Chapter 13 — Password reset and password change

### A. What is it?

- **Reset (forgot password):** you don't know your password, so you prove you control the inbox instead.
- **Change:** you know your current password and want a new one.

### B. Why do they need care?

Reset is an account-takeover path. If it leaks whether an email exists, uses guessable tokens or
leaves old sessions alive, it becomes the easiest way in.

### C. Core concept

Both flows **revoke every existing session**, because the old password may be compromised.
Change then issues a **fresh session for the current device**, so the user isn't kicked out.

### D. How it works here

**Forgot → reset**

1. `POST /auth/forgot-password {email}` → always `202` + *"If the address is registered, you will receive an email shortly."*
   Limits: 20 / 15 min per IP, 3 / 15 min per email.
2. For an existing active user: mark older unused reset tokens as used ("only the newest link
   works"), create a token (15 min), audit `auth.password_reset_requested`, email the link `/reset-password?token=…`.
3. `POST /auth/reset-password {token, new_password}`: lock the token row (`FOR UPDATE`), check
   it, set the new hash, **also set `is_email_verified = true`**, mark the token used, revoke all
   refresh tokens, set the Redis cutoff, audit `auth.password_reset_completed`.
4. The user signs in with the new password. (A reset does not log you in.)

**Change** (`POST /auth/change-password`, user session required, 5 / 5 min per user):

1. Verify the current password (401 if wrong).
2. Reject a new password equal to the current one (400).
3. Hash and store, revoke all refresh tokens, set the cutoff, audit.
4. Issue a new session for the **current tenant** and return it (cookie or body).

### E. Diagram

```
Forgot ─► 202 (always) ──email──► /reset-password?token=T
                                        │ POST {token:T, new_password}
                                        ▼
       lock token(sha256 T) ─ valid? ─ no ─► 400 "Invalid or expired password reset link."
                                        │ yes
                                        ▼
  users.password_hash = argon2(new) ; is_email_verified = true ; token.used_at = now
  refresh_tokens: revoke all for user ; Redis revoked:user:{id} = now ; audit
                                        ▼
                         200 "Password reset successfully. Please sign in…"
```

### F. Actual code

[auth_service.change_password](../backend/app/services/auth_service.py#L494-L520):

```python
async def change_password(
    db: AsyncSession,
    redis: Redis | None,
    user: User,
    tenant_id: uuid.UUID,
    current_password: str,
    new_password: str,
    meta: RequestMeta,
) -> IssuedTokens:
    """Policy: changing the password signs out every session, then issues a fresh
    session for the caller so they stay signed in on this device."""
    if not verify_password(current_password, user.password_hash):
        raise AuthenticationError("Current password is incorrect.")
    if verify_password(new_password, user.password_hash):
        raise DomainError("New password must be different from the current password.")
    user.password_hash = hash_password(new_password)
    await _revoke_user_refresh_tokens(db, user.id)
    await revoke_all_for_user(redis, str(user.id))
    await record_audit_event(db, "auth.password_changed", user_id=user.id, tenant_id=tenant_id, meta=meta)
    match = [m for m in await _active_memberships(db, user.id) if m[0].id == tenant_id]
    if not match:
        await db.commit()
        raise AuthenticationError("Active tenant membership required.")
    tenant, _, role = match[0]
    tokens = await issue_session(db, user, tenant, role, meta)
    await db.commit()
    return tokens
```

[auth_service.reset_password](../backend/app/services/auth_service.py#L546-L569), core lines:

```python
    if record is None or record.used_at is not None or record.expires_at <= now:
        raise DomainError("Invalid or expired password reset link.")
    ...
    user.password_hash = hash_password(new_password)
    # Proving control of the mailbox also proves the email address.
    user.is_email_verified = True
    record.used_at = now
    await _revoke_user_refresh_tokens(db, user.id)
    await revoke_all_for_user(redis, str(user.id))
```

### G. Line by line

- Change calls `verify_password` twice: the first proves identity, the second blocks "changing"
  to the same password (pointless, and it would still revoke every session).
- `_revoke_user_refresh_tokens` + `revoke_all_for_user`: the database half and the Redis half.
- The new session is issued **after** the cutoff, in the same second, and the strict `<` comparison keeps it valid.
- `is_email_verified = True` on reset: someone who registered but lost the verification email can recover through a reset.

### H. Practical example

Bob suspects his password leaked, so he changes it on his laptop. The laptop keeps working with a
new token pair. On his tablet, the next API call gets 401 (cutoff) and the refresh fails
(revoked), so it shows the login page.

### I. Behind the scenes

- Reset tokens: 32 random bytes; only the SHA-256 is stored; 15-minute expiry; row-locked; single-use.
- Tests: [`test_password_reset_flow`](../backend/tests/integration/test_auth_flows.py#L256) and
  [`test_change_password_policy_and_revocation`](../backend/tests/integration/test_auth_flows.py#L214).

### J. Common mistakes

- "No account with that email" on the forgot page.
- Reset tokens that stay valid after a newer one is issued, or after use.
- Not revoking sessions after a reset (an attacker who caused it stays signed in).
- Logging the reset link.

### K. Security notes

- ⚠️ No notification email *after* a password change or reset ("your password was changed"). **Not implemented**; recommended.
- ⚠️ A reset doesn't ask for MFA when MFA is enabled. A mailbox compromise is enough to reset
  the password, though the attacker still faces the TOTP challenge at login. That is a reasonable
  design, and it's the edge case to be ready to explain.

### L. Interview answer

> "Forgot-password always returns the same 202 and is rate-limited per IP and per email. Reset
> tokens are random, hashed, valid for 15 minutes, single-use, and only the newest one works. A
> reset or a change revokes every refresh token in the database and sets a Redis
> 'revoked-before' timestamp so every access token dies too. A change then issues a fresh session
> for the current device."

### M. Key takeaways

- The same response whether or not the email exists.
- Kill every session on any password change.
- Keep the current device signed in after a voluntary change.

---

## Chapter 14 — Multi-factor authentication (TOTP)

### A. What is it?

A second factor: a 6-digit code from an authenticator app that changes every 30 seconds
(**TOTP**, RFC 6238), plus 8 single-use **recovery codes** for when the phone is lost.

### B. Why?

Passwords leak (reuse, phishing, breaches). With MFA, a stolen password alone isn't enough.

### C. Core concept

The server and the app share a **secret seed**. Both compute `HMAC(seed, floor(time / 30))` → 6
digits. The same seed at the same time gives the same code. The server stores the seed
**encrypted**: it needs the original value to compute codes, so hashing is impossible.

### D. How it works here

| Step | Endpoint | What happens |
|---|---|---|
| 1 | `POST /mfa/setup` | New random base32 secret, Fernet-encrypted into `mfa_methods` (`is_verified=false`); returns the secret, an `otpauth://` URI and an SVG QR code as a data URI |
| 2 | `POST /mfa/verify-setup {code}` | Verifies a code (±1 step), marks the method verified, sets `users.mfa_enabled=true`, generates **8 recovery codes** (`xxxxxxxx-xxxxxxxx`, stored as SHA-256) and returns them **once** |
| 3 | `POST /auth/login` | Password OK + MFA on → `{status:"mfa_required", mfa_token}` (a 5-minute JWT with `type=mfa_challenge`) |
| 4 | `POST /auth/login/mfa {mfa_token, code \| recovery_code}` | Rate limit 5 / 5 min per user; verify the factor; mark the challenge **used** in Redis; issue the session |
| — | `GET /mfa/status` | `{enabled, recovery_codes_remaining}` |
| — | `POST /mfa/recovery-codes {password, code}` | Needs password + TOTP → replaces all codes |
| — | `POST /mfa/disable {password, code \| recovery_code}` | Needs password + a factor → deletes the method and the codes |

Replay protection: after a TOTP code is accepted, Redis stores `mfa:used:{user}:{code}` for 120 s
with `SET NX`, so **the same code can't be used twice**.

### E. Diagram

```
Login (password OK, mfa_enabled) ─► 200 {status:"mfa_required", mfa_token: JWT(type=mfa_challenge, 5 min)}
                                          │
User types 123456 ────────────────────────▼
POST /auth/login/mfa {mfa_token, code:"123456"}
  ├─ decode mfa_token (type must be mfa_challenge) ── bad ─► 401
  ├─ rate limit mfa-login:{user} 5/5min
  ├─ user active & mfa_enabled?
  ├─ verify_second_factor:
  │     TOTP: decrypt seed → pyotp.verify(code, valid_window=1)
  │           → Redis SET mfa:used:{user}:{code} NX EX 120  (replay → false)
  │     or recovery: SELECT unused hash FOR UPDATE → used_at=now
  │   fail ─► audit auth.mfa_failed → 401 "Invalid authentication code."
  ├─ Redis SET mfa:challenge:{jti} NX EX 360  (challenge single-use) ── reused ─► 401
  ├─ membership in tid still active?
  └─ issue_session → 200 {status:"authenticated", access_token…}
```

### F. Actual code

[mfa_service.py](../backend/app/services/mfa_service.py#L52-L59), TOTP verification with replay protection:

```python
async def _verify_totp(redis: Redis | None, user: User, method: MfaMethod, code: str) -> bool:
    code = code.strip().replace(" ", "")
    if not code.isdigit():
        return False
    if not pyotp.TOTP(decrypt_secret(method.encrypted_secret)).verify(code, valid_window=1):
        return False
    # Reject replay of the same code inside its validity window.
    return await consume_once(redis, f"mfa:used:{user.id}:{code}", ttl=120)
```

Recovery codes ([L62-L68](../backend/app/services/mfa_service.py#L62-L68)):

```python
async def _new_recovery_codes(db: AsyncSession, user: User) -> list[str]:
    await db.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id))
    codes = [f"{secrets.token_hex(4)}-{secrets.token_hex(4)}" for _ in range(RECOVERY_CODE_COUNT)]
    for c in codes:
        db.add(MfaRecoveryCode(user_id=user.id, code_hash=hash_token(c)))
    await db.flush()
    return codes
```

`consume_once` ([token_store.py](../backend/app/core/token_store.py#L60-L68)) is an atomic Redis `SET key 1 EX ttl NX`.

### G. Line by line

- `valid_window=1`: accepts the previous, current and next 30-second step, tolerating clock drift.
- `consume_once(..., ttl=120)`: 120 s covers the whole ±1-step acceptance window (90 s) with a margin.
- `decrypt_secret`: Fernet (AES-128-CBC + HMAC-SHA256). The key is `MFA_ENCRYPTION_KEY`, which is
  **required in production**. In development it is derived from the JWT secret ([crypto.py](../backend/app/core/crypto.py)).
- Recovery codes: `token_hex(4)` twice = 64 bits each; stored as SHA-256; matched after `strip().lower()`.
- `.with_for_update()` on recovery-code use, so two concurrent uses of one code can't both succeed.
- The challenge's `jti` is consumed only **after** a correct code, so a wrong code doesn't burn the
  challenge and the user can retry (within 5 tries per 5 minutes).

### H. Practical example

1. Security page → "Enable" → a QR code appears; scan it with an authenticator app.
2. Type `482913` → 8 recovery codes appear, e.g. `3f9a1c2e-7b4d0a91`, with a note to store them safely.
3. Next login: after the password, the page asks for the 6-digit code.
4. Phone lost → "Use a recovery code instead" → that code is now used (7 left).

### I. Behind the scenes

- The E2E test computes real TOTP codes with the `otpauth` library from the secret shown in the
  UI ([frontend/e2e/app.spec.ts](../frontend/e2e/app.spec.ts#L143)).
- ⚠️ If Redis is down in **development**, `consume_once` returns `True` (fail open), so replay
  protection is off. In production it fails closed with a 503.
- `begin_enrollment` refuses if MFA is already on: "MFA is already enabled. Disable it before enrolling a new device."

### J. Common mistakes

- Hashing the TOTP seed (codes can no longer be verified) or storing it in plaintext.
- Issuing full tokens before the second factor.
- Letting the pre-MFA token call APIs (prevented here by the `type` claim).
- No rate limit on codes. A million possibilities are brute-forceable without one.
- Recovery codes stored in plaintext, or reusable.

### K. Security notes

| Threat | Defence |
|---|---|
| Code brute force | 5 / 5 min per user on `/auth/login/mfa` and on `/mfa/verify-setup`, `/mfa/disable` and `/mfa/recovery-codes` |
| Code replay | Redis `SET NX` per user + code for 120 s |
| Challenge replay | Redis `SET NX` per challenge `jti` |
| DB leak | Seeds encrypted (Fernet), recovery codes hashed |
| Disabling MFA with only a stolen session | Needs the password **and** a code |
| ⚠️ Real-time phishing relay | TOTP is phishable. **WebAuthn/passkeys are not implemented** |

### L. Interview answer

> "We support TOTP. Enrolment generates a seed, encrypted with Fernet because the server needs the
> plaintext to compute codes, and returns a QR code. Confirming the first code turns MFA on and
> returns eight hashed, single-use recovery codes. At login, a correct password with MFA on only
> returns a five-minute challenge JWT with its own token type, so it can't be used as an access
> token. The second step is rate-limited, uses Redis SET NX to block code replay and challenge
> reuse, and only then issues tokens. Disabling MFA needs the password and a factor."

### M. Key takeaways

- Encrypt seeds, hash recovery codes.
- The challenge token is typed, short-lived and single-use.
- Without rate limiting and replay protection, TOTP is weak.

---

## Chapter 15 — OAuth / OpenID Connect (not implemented)

> ⚠️ **NOT IMPLEMENTED.** There is no "Sign in with Google/Microsoft/GitHub", no OAuth 2.0
> authorization server and no OIDC client in this repository. Searching `backend/app` and
> `frontend/src` for "oauth", "oidc" or provider names only finds one UI sentence that names
> authenticator apps (such as Google Authenticator) for TOTP.

What *is* related:

- The **token design follows OAuth 2.0 security best practice**: short-lived bearer access
  tokens, refresh-token rotation with reuse detection, and `iss`/`aud` validation.
- `users.password_hash` is **nullable** in the schema, which would allow future passwordless or
  federated accounts. **Nothing creates such accounts today**, and `verify_password` treats a
  missing hash as "always false, but spend the same time".

### How you would add OIDC (a design sketch; this is not code in the repo)

```
SPA ─► GET /auth/oidc/{provider}/start ─► 302 to the provider (state, nonce, PKCE code_challenge)
Provider ─► GET /auth/oidc/{provider}/callback?code&state
API: check state, exchange the code (+ code_verifier), validate the id_token
     (iss, aud, exp, nonce, signature via the provider's JWKS),
     find or link the user by provider subject (new table user_identities(provider, subject, user_id)),
     then call the existing issue_session(...)   ← everything after login stays the same
```

Interview tip: if asked, say clearly *"SSO wasn't in scope; here is how I'd add it without
changing the session model."* Never claim it exists.

**Key takeaways:** not implemented; the token and session layer is ready for it; adding it
needs a `user_identities` table, PKCE, state/nonce checks and JWKS validation.

---
---

# PART 4: AUTHORIZATION AND MULTI-TENANCY

---

## Chapter 16 — Authentication vs authorization

### A. What is it?

| | Authentication (AuthN) | Authorization (AuthZ) |
|---|---|---|
| Question | *Who are you?* | *What may you do, here?* |
| Evidence | Password, TOTP, token signature, API key | Membership, role, permissions, tenant |
| Failure status | **401 Unauthorized** (send `WWW-Authenticate`) | **403 Forbidden** (or **404** to hide existence) |
| In this code | `get_token_payload`, `get_current_user`, `api_key_service.authenticate` | `get_auth_context`, `require_permission`, service guards, RLS |

### B. Why keep them separate?

Mixing them causes classic bugs: "logged in" treated as "allowed", or a role read from the token
(AuthN data) used as AuthZ truth.

### C. Core concept: status codes carry meaning

- **401**: "I don't know who you are". The client should refresh or sign in again. The SPA's
  axios interceptor refreshes only on 401.
- **403**: "I know who you are, and the answer is no". Refreshing won't help.
- **404 for other tenants' objects**: "this doesn't exist *for you*". Tenant-scoped lookups
  filter by `tenant_id`, so another tenant's ID isn't found. That avoids confirming it exists.

### D–E. How it works here

```
Request ─► AuthN: decode JWT / API key ─ fail ─► 401
            │
            ▼
         AuthN: user active & verified? ─ no ─► 401
            │
            ▼
         Tenant: active membership in active tenant? ─ no ─► 403 "Active organization membership required."
            │
            ▼
         AuthZ: route permission present? ─ no ─► 403 "Missing required permission: …" (+ audit authz.denied)
            │
            ▼
         Service guards (escalation, last admin, own membership) ─ no ─► 403 / 409 / 400
            │
            ▼
         Object lookup scoped by tenant_id (+ RLS) ─ not found ─► 404
```

### F. Actual code

[deps.py](../backend/app/api/deps.py#L38-L39) builds the 401 with the RFC-required header:

```python
def _unauthorized(detail: str = "Not authenticated.") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})
```

### G–I. Line by line, example, behind the scenes

- An expired token → 401 → the SPA refreshes silently → retries → success. The user never notices.
- A Member opening `/app/audit-logs` → the frontend guard redirects to `/app/unauthorized`. If they
  call the API directly with curl → 403 and an `authz.denied` audit row.
- Tested by [`test_12_request_tampering_cannot_bypass_authorization`](../backend/tests/security/test_tenant_isolation.py#L166).

### J. Common mistakes

- Returning 403 for an expired token, so the client never refreshes.
- Returning 401 for a permission failure, so the client refreshes in a loop.
- Returning 403 for another tenant's object, which confirms it exists.

### K. Security notes

Authorization failures are **audited** (`authz.denied` with the missing permission, path and method), which helps detect probing.

### L. Interview answer

> "Authentication proves identity and fails with 401; authorization decides access within a
> tenant and fails with 403, or 404 when revealing existence would leak information. In our
> FastAPI app they're separate dependency layers, and the SPA only attempts a token refresh on 401."

### M. Key takeaways

- 401 = who? 403 = no. 404 = not yours (and we won't say).
- AuthZ always comes after AuthN and uses server-side data.

---

## Chapter 17 — Role-Based Access Control (RBAC)

### A. What is it?

Users get **roles**; roles bundle **permissions**; endpoints require permissions.
`user → membership(tenant) → role → permissions`.

### B. Why?

Assigning permissions per user doesn't scale, and checking role *names* in code (`if role == "Admin"`)
breaks as soon as a customer wants a custom "Support" role.

### C. Core concept: check permissions, not role names

Endpoints say `require_permission("roles:create")`, never "require the Admin role". Roles are
just named bundles that tenants can define themselves.

### D. How it works here

**The permission catalogue** (17 codes, [rbac_service.py](../backend/app/services/rbac_service.py#L16-L36)):

| Resource | Codes |
|---|---|
| users | `users:read`, `users:create`*, `users:update`*, `users:delete`* |
| roles | `roles:read`, `roles:create`, `roles:update`, `roles:delete` |
| memberships | `memberships:read`, `memberships:invite`, `memberships:update`, `memberships:remove` |
| settings | `settings:read`, `settings:update` |
| audit | `audit_logs:read` |
| API keys | `api_keys:create`, `api_keys:revoke` |

\* ⚠️ `users:create`, `users:update` and `users:delete` exist in the catalogue (and can be granted)
but **no endpoint requires them**. Users join via invitations, not admin-created accounts. Even
`users:read` isn't checked by any route: `/users/me` only needs a user session, and member lists
use `memberships:read`.

**System roles** (created for every new tenant, `is_system=true`, can't be renamed, re-permissioned or deleted):

| Role | Permissions |
|---|---|
| **Admin** | all 17 |
| **Member** | `users:read`, `roles:read`, `memberships:read`, `settings:read` |

**Custom roles**: any tenant user with `roles:create` can create them, but only with permissions they hold themselves.

**Anti-escalation rules** (all in services, all tested):

| Rule | Where |
|---|---|
| You can't grant a permission you don't hold | `validate_grant` (roles, API keys, invites, membership changes) |
| You can't edit your own role's permissions | `update_role` (`actor_role_id == role.id` → 403) |
| You can't edit a role that has permissions you lack (removing them is escalation too) | `update_role` second `validate_grant` |
| You can't change or remove your own membership | `_guard_target` |
| You can't manage a member whose role outranks you | `_guard_target` → `validate_grant(target role perms)` |
| The tenant must keep ≥ 1 active Admin | `_ensure_other_admin_exists` (409) |
| System roles are immutable | `update_role` / `delete_role` (400) |
| A role in use can't be deleted | `delete_role` (409) + FK `RESTRICT` |

### E. Diagram

```
             ┌──────────────┐   1   *  ┌───────────────────┐  *   1 ┌──────────┐
  users ────►│ memberships  │─────────►│      roles        │◄────────│ tenants  │
             │ status=active│          │ Admin  (system)   │         └──────────┘
             └──────────────┘          │ Member (system)   │
                                       │ Support (custom)  │
                                       └────────┬──────────┘
                                                │ role_permissions
                                                ▼
                                   permissions (global catalogue, 17 codes)

  Route: DELETE /roles/{id}  ── requires ──►  roles:delete
  Effective permissions = codes linked to the caller's role in the token's tenant (read from the DB)
```

### F. Actual code

[rbac_service.validate_grant](../backend/app/services/rbac_service.py#L82-L92):

```python
def validate_grant(requested: set[str], actor_permissions: frozenset[str]) -> set[str]:
    """Reject unknown codes and any permission the actor does not hold (no escalation)."""
    unknown = requested - ALL_PERMISSION_CODES
    if unknown:
        raise DomainError(f"Unknown permissions: {', '.join(sorted(unknown))}")
    escalation = requested - actor_permissions
    if escalation:
        raise PermissionDeniedError(
            f"You cannot grant permissions you do not hold: {', '.join(sorted(escalation))}"
        )
    return requested
```

[rbac_service.update_role](../backend/app/services/rbac_service.py#L151-L177) (core):

```python
    role = await get_tenant_role(db, tenant_id, role_id)
    if role.is_system and (name is not None or codes is not None):
        raise DomainError("System roles cannot be renamed or have their permissions changed.")
    if codes is not None:
        if actor_role_id == role.id:
            raise PermissionDeniedError("You cannot change the permissions of your own role.")
        validate_grant(codes, actor_permissions)
        # Removing permissions the actor doesn't hold is also an escalation vector
        # (it lets a lower role edit a higher one), so require them too.
        validate_grant(set(await get_role_permissions(db, role.id)), actor_permissions)
        await set_role_permissions(db, role, codes)
```

### G. Line by line

- `requested - ALL_PERMISSION_CODES`: set difference. Typos and invented codes give 400, not silent acceptance.
- `requested - actor_permissions`: anything left is something you'd be handing out that you don't have → 403.
- `get_tenant_role(db, tenant_id, role_id)`: filters by **both** the ID and the caller's tenant. Another tenant's role ID → 404.
- The second `validate_grant` on the role's *current* permissions stops a "Manager" from editing
  (e.g. stripping) a role more powerful than their own.
- `actor_role_id == role.id`: you can't give yourself more by editing your own role.

### H. Practical example (from [`test_privilege_escalation_guards`](../backend/tests/security/test_tenant_isolation.py#L212))

The owner creates "Manager" with `roles:read/create/update`, `memberships:read/update/invite`.

| Manager tries to… | Result |
|---|---|
| Create role "Sneaky" with `api_keys:create` | **403** (doesn't hold it) |
| Create role "Reader" with `roles:read` | **201** |
| Change the Manager role's own permissions | **403** |
| Promote an employee to Admin | **403** (Admin has permissions the Manager lacks) |
| Suspend an Admin | **403** (the target outranks the actor) |
| (Owner) Edit or delete the Admin system role | **400** |

### I. Behind the scenes

- Permissions are loaded per request by `get_role_permissions` (a join of `role_permissions` and `permissions`) and kept in a `frozenset`.
- `role_permissions` is replaced wholesale on update (delete, then insert the sorted codes).
- Every change is audited: `role.created`, `role.updated` (field names only), `role.deleted`, `membership.updated`, `membership.removed`, `membership.invited`.

### J. Common mistakes

- `if user.role == "admin"` checks scattered in code.
- Letting role editors grant anything (escalation to Admin in one request).
- Forgetting that *removing* permissions from a higher role is also an attack.
- Letting the last Admin demote themselves → an unmanageable tenant.

### K. Security notes

- ⚠️ Permissions are **flat** (no hierarchy, no wildcards, no resource-level ACLs such as "edit only
  your own team"). The unused `department` column hints at attribute-based rules that **are not implemented**.
- ⚠️ No permission cache. That's correct (instant changes) but it costs DB queries on every request.

### L. Interview answer

> "We use tenant-scoped RBAC with a fixed catalogue of 17 permission codes. Each tenant gets two
> immutable system roles, Admin and Member, and can create custom roles. Routes check permission
> codes, never role names. The important part is the escalation guards: you can only grant
> permissions you hold, can't edit your own role, can't manage someone whose role outranks yours,
> and a tenant can never lose its last active Admin. Permissions are always loaded from the
> database for the tenant in the token."

### M. Key takeaways

- Check permissions, not role names.
- "Grant only what you hold" stops escalation.
- Protect the last Admin, and make system roles immutable.

➡️ Deeper, with an endpoint → permission matrix: [AUTHORIZATION_AND_RBAC.md](AUTHORIZATION_AND_RBAC.md)

---

## Chapter 18 — FastAPI authorization dependencies

### A. What is it?

Reusable FastAPI dependencies that turn a request into an `AuthContext` (who, which tenant,
which permissions), or reject it.

### B. Why?

If every route did its own checks, one would eventually be forgotten. With dependencies, **the
route signature is the security policy**.

### C. Core concept: the dependency ladder

| Dependency | Gives you | Use it for |
|---|---|---|
| `get_token_payload` | Validated, non-revoked JWT claims | building block |
| `get_current_user` | Active, verified `User` (no tenant check) | user-level endpoints: MFA, sessions, logout-all, accept-invite, switch-tenant |
| `get_auth_context` | `AuthContext` (tenant, membership, role, permissions); also accepts `X-API-Key` | building block |
| `get_user_context` | `AuthContext`, but **rejects API keys** (403) | `/users/me`, change-password, creating API keys |
| `require_permission(*codes)` | `AuthContext` with **all** codes present | every tenant-scoped resource endpoint |
| `require_role(*names)` | `AuthContext` whose role name matches | ⚠️ **defined but not used by any endpoint** |

### D. How `get_auth_context` works

1. If `X-API-Key` is present **and** there's no Bearer token → authenticate the key (Chapter 20), rate-limit it, return a context with `api_key` set and `user=None`.
2. Otherwise: validate the JWT (+ Redis revocation) → load the user (active and verified) →
   **`set_tenant_context(db, tid)`** (RLS) → one query for tenant + membership + role, requiring an
   active membership and an active tenant → 403 if missing → load permissions.

### E. Diagram

```
require_permission("memberships:update")
        │
        ▼
get_auth_context ──X-API-Key only?──► api_key_service.authenticate ─► AuthContext(api_key, scoped perms)
        │ no
        ▼
get_token_payload ─► get_current_user ─► set_tenant_context(tid) ─► SELECT tenant ⋈ membership ⋈ role
        │                                                              (status active, tenant active)
        ▼                                                                         │ none → 403
AuthContext(tenant, user, membership, role, permissions=get_role_permissions(role))
        │
        ▼
missing = codes - permissions ── non-empty ─► audit authz.denied → commit → 403
        │ empty
        ▼
endpoint runs with ctx
```

### F. Actual code

[deps.py](../backend/app/api/deps.py#L93-L170):

```python
async def get_auth_context(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    db: AsyncSession = Depends(get_db),
) -> AuthContext:
    if x_api_key and credentials is None:
        principal = await api_key_service.authenticate(db, x_api_key)
        if principal is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid API key.")
        await enforce_rate_limit(
            request, f"apikey:{principal.key.id}", settings.RATE_LIMIT_API_KEY_PER_MINUTE, 60
        )
        return AuthContext(tenant=principal.tenant, permissions=principal.permissions, api_key=principal.key)

    payload = await get_token_payload(request, credentials)
    user = await get_current_user(payload, db)
    tenant_id = uuid.UUID(payload["tid"])
    await set_tenant_context(db, tenant_id)

    row = (
        await db.execute(
            select(Tenant, TenantMembership, Role)
            .join(TenantMembership, TenantMembership.tenant_id == Tenant.id)
            .join(Role, Role.id == TenantMembership.role_id)
            .where(
                Tenant.id == tenant_id,
                TenantMembership.user_id == user.id,
                TenantMembership.status == "active",
                Tenant.is_active.is_(True),
            )
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Active organization membership required.")
    tenant, membership, role = row
    return AuthContext(
        tenant=tenant,
        permissions=await get_role_permissions(db, role.id),
        user=user,
        membership=membership,
        role=role,
        token_payload=payload,
    )


def require_permission(*codes: str):
    """``Depends(require_permission("users:read"))`` - all listed codes are required."""

    async def checker(
        request: Request,
        ctx: AuthContext = Depends(get_auth_context),
        db: AsyncSession = Depends(get_db),
    ) -> AuthContext:
        missing = [c for c in codes if c not in ctx.permissions]
        if missing:
            await record_audit_event(
                db,
                "authz.denied",
                user_id=ctx.actor_id,
                tenant_id=ctx.tenant.id,
                meta=RequestMeta.from_request(request),
                details={"missing": missing, "path": request.url.path, "method": request.method},
            )
            await db.commit()
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, f"Missing required permission: {', '.join(missing)}"
            )
        return ctx

    return checker
```

Using it in a route ([memberships.py](../backend/app/api/v1/endpoints/memberships.py#L28-L32)):

```python
@router.get("/memberships", response_model=list[MemberOut])
async def list_members(
    ctx: AuthContext = Depends(require_permission("memberships:read")), db: AsyncSession = Depends(get_db)
):
    return await membership_service.list_members(db, ctx.tenant.id)
```

### G. Line by line

- `x_api_key and credentials is None`: if both are sent, the **Bearer token wins**, so you can't mix credentials.
- `set_tenant_context(db, tenant_id)` comes **before** the membership query, so RLS already limits
  rows to the token's tenant. A forged `tid` can't happen anyway (the signature), but RLS is the second wall.
- `TenantMembership.status == "active"` and `Tenant.is_active`: suspension or a disabled tenant
  takes effect on the **next request**, not when the token expires (tests `test_7b`, `test_9`).
- `require_permission` is a **factory**: it returns a new `checker` closure for each set of
  codes. FastAPI caches `get_auth_context` and `get_db` per request, so stacking dependencies doesn't repeat work.
- `ctx.actor_id`: the user ID, or for API keys the key creator's ID, so audit rows always have an actor.
- `await db.commit()` before raising: the denial audit row is persisted even though the request fails.

### H. Practical example

| Caller | `GET /api/v1/memberships` |
|---|---|
| No token | 401 "Not authenticated." |
| Expired or tampered token | 401 "Invalid or expired access token." |
| After logout (jti denylisted) | 401 "Token has been revoked." |
| Suspended in this tenant | 403 "Active organization membership required." |
| Member (has `memberships:read`) | 200, this tenant's members only |
| Custom role without it | 403 "Missing required permission: memberships:read" |
| API key with scope `memberships:read` | 200 (if its creator still has the permission) |

### I. Behind the scenes

One protected request typically costs: 1 Redis `EXISTS` + 1 Redis `GET` (revocation), and DB
queries for the user, tenant+membership+role, and permissions, all inside one transaction whose
`after_begin` hook has already set the RLS variables.

### J. Common mistakes

- `Depends(require_permission)` without calling it (passes the factory itself, not a checker).
- Checking permissions inside the route body (easy to forget on a new route).
- Reading `tenant_id` from a header or the request body instead of the verified token.

### K. Security notes

The `AuthContext` is the *only* place endpoints get the tenant from, and every service call passes
`ctx.tenant.id` explicitly. Combined with RLS, that gives two independent tenant filters.

### L. Interview answer

> "Authorization is a FastAPI dependency factory, `require_permission(*codes)`. It builds an
> AuthContext from either a JWT or an API key, re-reads the membership and role from the database,
> pins the session's RLS tenant, checks the codes, and audits and rejects with 403 if any are
> missing. Endpoints just declare `Depends(require_permission('roles:create'))`, so the security
> policy is visible in the signature."

### M. Key takeaways

- The signature is the policy.
- Tenant comes from the token, permissions from the DB.
- Denials are audited.

---

## Chapter 19 — Multi-tenant isolation

### A. What is it?

Guaranteeing that one tenant can never read or modify another tenant's data, even if a developer
forgets a `WHERE tenant_id = …`.

### B. Why?

Cross-tenant leaks (BOLA/IDOR, OWASP API Security #1) are the most damaging SaaS bug. One forgotten
filter in one endpoint exposes every customer.

### C. Core concept: defence in depth with two walls

```
Wall 1 (application): every tenant-scoped query filters by ctx.tenant.id taken from the token
Wall 2 (database):    PostgreSQL Row-Level Security hides rows of other tenants, even if Wall 1 has a bug
```

### D. How it works here

**1. The database role.** Migration [b8d4f0e3c5a2](../backend/alembic/versions/b8d4f0e3c5a2_row_level_security.py)
creates `saas_app`: `NOLOGIN NOSUPERUSER NOBYPASSRLS`. Every pooled connection runs
`SET ROLE saas_app` when it opens ([session.py](../backend/app/db/session.py#L48-L58)), so policies
apply even if `DATABASE_URL` logs in as a superuser in local Docker. (Superusers and table owners
bypass RLS; a role that isn't either does not.)

**2. FORCE RLS on 5 tenant tables**: `roles`, `tenant_memberships`, `api_keys`, `invitations`, `audit_logs`:

```sql
ALTER TABLE roles ENABLE ROW LEVEL SECURITY;
ALTER TABLE roles FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON roles
  USING      (current_setting('app.rls_bypass', true) = 'on'
              OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
  WITH CHECK (… same expression …);
```

- `USING` filters what can be **read, updated or deleted**; `WITH CHECK` filters what can be **inserted or updated into**.
- `current_setting(…, true)`: the `true` means "return NULL if unset" instead of erroring.
- `NULLIF(…, '')::uuid`: an empty tenant → NULL → `tenant_id = NULL` is never true → **no rows** (fail closed).

**3. Transaction-local context.** `set_config(name, value, is_local => true)` lasts only until the
end of the current transaction. The `after_begin` hook re-applies the session's intended context at
the start of **every** transaction:

```python
@event.listens_for(RLSSession, "after_begin")
def _apply_rls_context(session: Session, _transaction, connection) -> None:
    tenant_id = session.info.get("tenant_id")
    bypass = session.info.get("rls_bypass", False)
    connection.execute(
        text(
            "SELECT set_config('app.current_tenant_id', :tid, true),"
            " set_config('app.rls_bypass', :bypass, true)"
        ),
        {"tid": str(tenant_id) if tenant_id else "", "bypass": "on" if bypass else "off"},
    )
```

([session.py L65-L75](../backend/app/db/session.py#L65-L75))

**4. Three context modes:**

| Mode | Set by | Used for |
|---|---|---|
| **Fail-closed** (default) | nothing | Any session that never declared a context sees **zero** tenant rows |
| **Tenant** | `set_tenant_context(db, tid)` | Every tenant-scoped request (in `get_auth_context`), API keys after lookup, invitation accept after lookup |
| **System bypass** | `set_system_context(db)` | Trusted cross-tenant auth flows: register, login membership lookup, refresh, API-key lookup by prefix, invitation lookup, listing "my organisations" |

`audit_service.record_audit_event` elevates to bypass **for a single flush only** when writing an
event outside the current tenant context (e.g. user-level events with `tenant_id = NULL`), then
switches it off again ([audit_service.py L49-L59](../backend/app/services/audit_service.py#L49-L59)).

**5. Pool safety.** Because the settings are transaction-local, a pooled connection handed to the
next request carries **no** tenant context. Proven by
[`test_context_does_not_leak_across_transactions`](../backend/tests/security/test_rls.py#L81) and
[`test_concurrent_cross_tenant_requests_do_not_leak`](../backend/tests/security/test_tenant_isolation.py#L299)
(20 interleaved concurrent requests from two tenants).

**6. Application wall + BOLA/IDOR.** Every service lookup of a tenant-owned object filters by both
ID and tenant, e.g. `get_tenant_role`, `_get_membership`, `revoke_key` and `revoke_invitation`. A
UUID from another tenant → **404**.

**7. Schema wall.** The composite FK `(role_id, tenant_id) → roles(id, tenant_id)` (Chapter 6).

### E. Diagram

```
                Request with JWT {tid: A}
                          │
         get_auth_context: set_tenant_context(db, A) → db.info = {tenant_id: A, rls_bypass: False}
                          │
          ┌───────────────┴─────────────────────────────────────────────────┐
          │ BEGIN  (after_begin hook)                                        │
          │   set_config('app.current_tenant_id','A', true)                  │
          │   set_config('app.rls_bypass','off', true)                       │
          │ SELECT … FROM tenant_memberships WHERE id = :id AND tenant_id = A│ ← Wall 1
          │   └─ Postgres adds:  AND tenant_id = 'A'  (policy)               │ ← Wall 2
          │ COMMIT  → settings vanish                                        │
          └──────────────────────────────────────────────────────────────────┘
                          │
          connection returns to the pool CLEAN → the next request (tenant B) starts fail-closed
```

### F–G. The RLS tests, line by line

From [tests/security/test_rls.py](../backend/tests/security/test_rls.py):

| Test | What it proves |
|---|---|
| `test_rls_enabled_and_forced` | `relrowsecurity` and `relforcerowsecurity` are true on all 5 tables |
| `test_app_role_cannot_bypass_rls` | `saas_app` is not superuser, not BYPASSRLS, and can't log in |
| `test_direct_sql_sees_only_current_tenant` | As tenant A, even `WHERE tenant_id = B` returns 0 rows |
| `test_no_context_fails_closed` | No context → `count(*) = 0` on every tenant table |
| `test_cross_tenant_write_blocked` | `UPDATE … WHERE tenant_id = B` affects 0 rows; `INSERT` with tenant B raises "row-level security" |
| `test_context_does_not_leak_across_transactions` | Same connection, new transaction → back to 0 rows |
| `test_application_connections_run_as_app_role` | `SELECT current_user` from the app pool = `saas_app` |

The test helper does exactly what the app does, as raw SQL (the `text(...)` call is joined onto one line here):

```python
await conn.execute(text(f'SET LOCAL ROLE "{settings.DB_APP_ROLE}"'))
await conn.execute(
    text("SELECT set_config('app.current_tenant_id', :t, true), set_config('app.rls_bypass', :b, true)"),
    {"t": tenant_id or "", "b": "on" if bypass else "off"},
)
```

And the API-level tests in [test_tenant_isolation.py](../backend/tests/security/test_tenant_isolation.py)
(tenant A: owner, admin, employee; tenant B: owner, employee):

| # | Attack | Expected |
|---|---|---|
| 1 | Employee A lists members, and tampers with the JWT signature | Sees only tenant A; tampered token → 401 |
| 2–3 | Employee A updates or deletes tenant B's membership/role by ID | 403 (lacks permission) |
| 4 | **Admin A** modifies tenant B's roles/members by ID | **404** (not visible) |
| 5 | Admin A assigns or invites with tenant B's Admin role ID | 404 |
| 6 | Employee self-promotes | 403 |
| 7/7b | Removed or suspended member | 403 immediately, refresh → 401 |
| 8/9 | Disabled user / tenant | 401 / 403, refresh → 401 |
| 12 | Extra `tenant_id` field in the body; random UUIDs | 422; 404 |

### H. Practical example

Admin of Acme calls `PATCH /api/v1/roles/<Globex role UUID>`:
1. `require_permission("roles:update")` passes (they're an Admin *in Acme*).
2. `get_tenant_role(db, acme_id, globex_role_id)` → `WHERE id = … AND tenant_id = acme` → no row.
3. Even without that filter, RLS (tenant = Acme) would hide the row.
4. → **404 "Role not found."**. Acme learns nothing about Globex.

### I. Behind the scenes and known gaps

- ⚠️ **Not RLS-protected:** `tenants`, `users`, `permissions`, `role_permissions`, `refresh_tokens`,
  email/password tokens, MFA tables and `login_attempts`. They are either global (users, tenants)
  or user-scoped and always accessed by user ID or token hash. `role_permissions` has no
  `tenant_id`, so it's protected only indirectly (you need a role ID you can see).
- ⚠️ The system bypass is powerful. Every call to `set_system_context` is a place to review carefully (each one is listed in the table above).
- In production, connect **directly** as a non-superuser role instead of relying on `SET ROLE`
  (the docstring in [session.py](../backend/app/db/session.py#L21-L23) says so).

### J. Common mistakes

- Using session-level `SET app.tenant = …` (not `LOCAL`), which leaks to the next request on a pooled connection.
- Enabling RLS without `FORCE` and connecting as the table owner, so the policies are silently ignored.
- Testing RLS as a superuser (it always "works", because superusers bypass it).
- Taking the tenant ID from a URL or header instead of the signed token.
- Returning 403 instead of 404 for other tenants' objects.

### K. Security notes

Wall 1 catches bugs early with clear errors; Wall 2 makes a forgotten filter a non-event instead
of a breach. Tests check **both walls** separately: API tests for Wall 1, raw-SQL tests for Wall 2.

### L. Interview answer

> "Isolation has two independent walls. In the application, the tenant comes only from the signed
> token and every lookup filters by ID and tenant, so foreign IDs return 404. In the database, five
> tenant tables have forced Row-Level Security, and the app connects through a NOBYPASSRLS role.
> A SQLAlchemy after_begin hook sets the tenant as a transaction-local setting, so it can never leak
> through the connection pool, and a session with no context sees nothing. Trusted auth flows such
> as login opt into an explicit bypass. We test RLS with raw SQL as the app role, including
> fail-closed behaviour and blocked cross-tenant writes."

### M. Key takeaways

- Two walls: the query filter + RLS (and the composite FK).
- `set_config(..., true)` = transaction-local = pool-safe.
- Fail closed by default; bypass only deliberately.

➡️ Deeper: [MULTI_TENANT_SECURITY.md](MULTI_TENANT_SECURITY.md)

---
---

# PART 5: MACHINE ACCESS AND PROTECTION

---

## Chapter 20 — API keys

### A. What is it?

A long-lived credential for **scripts and integrations** (CI jobs, back-office tools) to call the
API without a human login. The format is `ak_live_<8 hex>.<secret>`, sent as the `X-API-Key` header.

### B. Why not just use a user's JWT?

JWTs expire after 15 minutes and need interactive login or MFA. A machine needs a credential that
is **scoped** (least privilege), **revocable**, **expirable** and **attributable** to a human.

### C. Core concept: a prefix for lookup, a hashed secret for verification

```
ak_live_1a2b3c4d . kX9…43 random chars…
└──── prefix ────┘ └──── secret ────┘
 stored in clear,    only SHA-256 stored,
 UNIQUE, indexed     compared in constant time
```

Effective permissions = **key scopes ∩ the creator's current role permissions**. A key can never
do more than the person who made it can do *right now*.

### D. How it works here

| Step | Detail |
|---|---|
| Create | `POST /api-keys {name, scopes, expires_in_days}`. Requires `api_keys:create` **and** a user session (an API key can't mint keys). Scopes go through `validate_grant` (can't exceed the creator). `expires_in_days` defaults to **90** (1–365; `null` = never). The full key is returned **once** |
| List | `GET /api-keys` (requires `api_keys:create`): prefix, scopes, `last_used_at`, `expires_at`, active flag. Never the secret |
| Use | `X-API-Key: ak_live_….…` and **no** `Authorization` header |
| Revoke | `DELETE /api-keys/{id}` (requires `api_keys:revoke`) → `is_active = false` |
| Rate limit | 600 requests / minute per key |
| Auto-disable | If the creator is removed, suspended or deactivated, or the tenant is disabled, the key stops working |

### E. Diagram

```
X-API-Key: ak_live_1a2b3c4d.SECRET
      │ partition(".") → prefix, secret
      ▼ prefix starts with "ak_live_", secret non-empty, len(prefix) ≤ 32 ?  ─ no → 401 "Invalid API key."
      ▼ set_system_context (tenant unknown yet)
      ▼ SELECT api_keys WHERE key_prefix = 'ak_live_1a2b3c4d'
      ▼ constant_time_equals(secret_hash, sha256(SECRET)) and is_active and not expired ─ no → 401
      ▼ set_tenant_context(key.tenant_id)   ← drop the bypass for the rest of the request
      ▼ creator still an active member of an active tenant? ─ no → 401
      ▼ effective = key.scopes ∩ role_permissions(creator's role)
      ▼ last_used_at = now, commit
      ▼ rate limit apikey:{id} 600/min
      ▼ AuthContext(tenant, permissions=effective, api_key=key, user=None)
```

### F. Actual code

[api_key_service.authenticate](../backend/app/services/api_key_service.py#L91-L128):

```python
async def authenticate(db: AsyncSession, raw_key: str) -> ApiKeyPrincipal | None:
    prefix, _, secret = raw_key.strip().partition(".")
    if not prefix.startswith(KEY_PREFIX) or not secret or len(prefix) > 32:
        return None
    await set_system_context(db)  # tenant unknown until the key is found
    key = (await db.execute(select(ApiKey).where(ApiKey.key_prefix == prefix))).scalar_one_or_none()
    now = datetime.now(UTC)
    if (
        key is None
        or not constant_time_equals(key.secret_hash, hash_token(secret))
        or not key.is_active
        or (key.expires_at is not None and key.expires_at <= now)
    ):
        return None
    await set_tenant_context(db, key.tenant_id)  # drop bypass for the rest of the request

    row = (...)  # Tenant ⋈ membership ⋈ User ⋈ Role for the creator, all active
    if row is None:  # creator removed/suspended -> key stops working
        return None
    tenant, creator, role = row
    effective = frozenset(key.scopes) & await get_role_permissions(db, role.id)
    key.last_used_at = now
    await db.commit()
    return ApiKeyPrincipal(key=key, tenant=tenant, creator=creator, permissions=effective)
```

### G. Line by line

- `partition(".")`: splits once; no exceptions on malformed input.
- `len(prefix) > 32`: rejects absurd input before touching the DB.
- `set_system_context` → lookup → `set_tenant_context`: the bypass lasts for **one indexed lookup by
  prefix** only. Everything after that runs under the key's tenant.
- `constant_time_equals`: no timing side channel when comparing hashes.
- `frozenset(key.scopes) & role_permissions`: the intersection, so demoting the creator immediately shrinks the key.
- Secret generation in `create_key`: `secrets.token_urlsafe(32)` (256 bits). Prefix: `token_hex(4)`.

### H. Practical example (from [`test_api_key_lifecycle_scopes_and_revocation`](../backend/tests/integration/test_mfa_and_api_keys.py#L92))

```bash
# create (as Admin, with a Bearer token)
POST /api/v1/api-keys {"name":"CI bot","scopes":["memberships:read"]}
→ 201 {"id":"…","key_prefix":"ak_live_1a2b3c4d","api_key":"ak_live_1a2b3c4d.<secret shown once>", …}

GET /api/v1/memberships  with X-API-Key  → 200
GET /api/v1/roles        with X-API-Key  → 403 Missing required permission: roles:read
POST /api/v1/api-keys    with X-API-Key  → 403 This endpoint requires a user session.
DELETE /api/v1/api-keys/{id} (as Admin)  → 200, then any use → 401 Invalid API key.
```

### I. Behind the scenes

- `api_keys` is RLS-protected; the prefix lookup is the single place that needs the bypass.
- Audit: `api_key.created` (prefix + scopes; **never** the secret) and `api_key.revoked`.
- `last_used_at` is written (and committed) on **every** authenticated call, which is one write per request. Fine at this scale; batch it at very high volume.

### J. Common mistakes

- Storing API keys in plaintext, or looking them up by full hash with a non-constant comparison.
- Keys with all permissions by default.
- Keys that outlive their creator's access.
- Showing the key again on the list page.

### K. Security notes

- ⚠️ No key rotation helper (create a new key, then revoke the old one manually).
- ⚠️ No IP allow-listing per key. **Not implemented.**
- The `ak_live_` prefix lets secret scanners (e.g. GitHub secret scanning with a custom pattern) detect leaked keys.

### L. Interview answer

> "API keys look like `ak_live_<prefix>.<secret>`. We store the prefix for indexed lookup and only
> the SHA-256 of the secret, compared in constant time. Keys are tenant-scoped, expire after 90
> days by default, can be revoked, and are rate-limited per key. Their effective permissions are
> the intersection of their scopes and the creator's current role, so a key can never exceed, or
> outlive, its creator's access. Keys can't create other keys."

### M. Key takeaways

- Prefix for lookup, hashed secret for verification.
- Effective = scopes ∩ the creator's current permissions.
- Shown once; revocable; expiring; audited.

---

## Chapter 21 — Redis and rate limiting

### A. What is it?

Redis is an in-memory key–value store with atomic operations and TTLs. This project uses it for
**four** things:

| Use | Key pattern | Operation |
|---|---|---|
| Rate-limit counters | `rl:{scope}:{id}` | `INCR` + `EXPIRE` |
| Single access-token revocation | `revoked:jti:{jti}` | `SET … EX` / `EXISTS` |
| Per-user revocation cutoff | `revoked:user:{user_id}` | `SET … EX` / `GET` |
| One-time markers (TOTP replay, MFA challenge) | `mfa:used:{user}:{code}`, `mfa:challenge:{jti}` | `SET … NX EX` |

### B. Why Redis rather than the DB?

These are hot paths (every request or every login), short-lived, and need atomic counters. Postgres
could do it, at the cost of more writes and table bloat.

### C. Core concept: fixed-window rate limiting

```
window = 900 s, limit = 5
first request:  INCR rl:k → 1, EXPIRE rl:k 900
next requests:  INCR → 2, 3, 4, 5  (allowed)
6th:            INCR → 6 > 5 → 429, Retry-After = TTL of rl:k
after 900 s:    key expires → counter resets
```

Fixed windows are simple and cheap. Their known weakness is a burst at the boundary (up to 2× the
limit across the edge of two windows). Sliding-window or token-bucket algorithms avoid that.
**They are not implemented here.**

### D. The limits (from [config.py](../backend/app/core/config.py#L51-L58))

| Key (scope) | Limit | Window | Where |
|---|---|---|---|
| `login-ip:{ip}` | 100 | 15 min | `/auth/login` |
| `login:{ip}:{email-hash}` | 5 | 15 min (reset on success) | `/auth/login` |
| `register:{ip}` | 20 | 1 h | `/auth/register` |
| `verify:{ip}`, `resend:{ip}`, `forgot:{ip}`, `reset:{ip}` | 20 | 15 min | email flows |
| `resend-acct:{email-hash}`, `forgot-acct:{email-hash}` | 3 | 15 min | per email |
| `mfa-login:{user}` | 5 | 5 min | `/auth/login/mfa` |
| `mfa:{user}` | 5 | 5 min | `/mfa/verify-setup`, `/disable`, `/recovery-codes` |
| `chpw:{user}` | 5 | 5 min | `/auth/change-password` |
| `refresh:{ip}` | 120 | 1 min | `/auth/refresh` |
| `apikey:{key_id}` | 600 | 1 min | every API-key request |

Setting `RATE_LIMIT_ENABLED=false` turns all of them off (useful in some local scenarios).

### E. Diagram

```
enforce_rate_limit(request, key, max, window)
   │ disabled? → return
   │ redis missing or error ─► production: 503 (fail closed) │ dev: return (fail open)
   ▼
 n = INCR rl:{key};  if n == 1: EXPIRE rl:{key} window
   ▼
 n > max ? ─ yes ─► 429 "Too many requests. Please try again later."  Retry-After: TTL
   │ no
   ▼ continue
```

### F. Actual code

[rate_limit.py](../backend/app/core/rate_limit.py#L23-L55):

```python
async def enforce_rate_limit(
    request: Request,
    key: str,
    max_attempts: int,
    window_seconds: int,
) -> None:
    if not settings.RATE_LIMIT_ENABLED:
        return
    redis = getattr(request.app.state, "redis", None)
    try:
        if redis is None:
            raise RuntimeError("Redis not configured")
        full_key = f"rl:{key}"
        current = await redis.incr(full_key)
        if current == 1:
            await redis.expire(full_key, window_seconds)
    except Exception:
        if settings.is_production:
            logger.error("Rate limiter unavailable; failing closed")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Service temporarily unavailable.",
            ) from None
        return

    if current > max_attempts:
        ttl = await redis.ttl(full_key)
        logger.warning("Rate limit exceeded", extra={"rate_limit_scope": key.split(":")[0]})
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please try again later.",
            headers={"Retry-After": str(max(ttl, 1))},
        )
```

### G. Line by line

- `INCR` is atomic, so concurrent requests can't both read "4" and both pass.
- `if current == 1: EXPIRE`: the window starts at the first hit. ⚠️ `INCR` and `EXPIRE` are two
  commands, not one atomic step: if the process dies between them, the key has no TTL and blocks that
  scope until someone deletes it. A Lua script or `SET key 0 EX w NX` followed by `INCR` would close the gap.
- Fail-closed in production: a missing limiter must not silently allow unlimited password guessing.
- The log line includes only the scope (`login`, `register`, …), never the email or IP.
- `Retry-After` lets the SPA show "Try again in N min" ([api.ts errorMessage](../frontend/src/lib/api.ts#L112-L130)).

### H. Practical example

Six wrong passwords for `alice@example.com` from one IP within 15 minutes → the 6th returns
`429` with `Retry-After: 873`. The UI shows "Too many attempts. Try again in 15 min." Tested by
[`test_login_rate_limited`](../backend/tests/integration/test_auth_flows.py#L133).

### I. Behind the scenes: the client IP

`client_ip()` uses `request.client.host`. Behind a proxy that's the proxy's IP, unless Uvicorn
rewrites it from `X-Forwarded-For`. The backend Dockerfile runs Uvicorn with `--proxy-headers
--forwarded-allow-ips "*"`.

> ⚠️ `--forwarded-allow-ips "*"` trusts `X-Forwarded-For` from **any** peer. That's fine when the
> API is reachable *only* through Nginx (as in compose), but if the API port is exposed directly, a
> client can spoof its IP and evade per-IP limits. In production set it to the proxy's address.

### J. Common mistakes

- Rate limiting in process memory (doesn't work with several workers or replicas).
- Using raw emails or IPs in keys that might be logged or exported. Emails are hashed here.
- Failing open in production.
- Trusting `X-Forwarded-For` blindly.

### K. Security notes

- Counters are per Redis instance; with several API replicas they must share the same Redis (they do, via `REDIS_URL`).
- ⚠️ No global or tenant-level quotas, and no CAPTCHA escalation. **Not implemented.**

### L. Interview answer

> "We use Redis fixed-window counters: atomic INCR with an expiry, and a 429 with Retry-After when
> the limit is exceeded. Login is limited per IP and per IP-plus-email-hash, and the account counter
> resets on success. In production the limiter fails closed if Redis is down. Redis also holds the
> access-token denylist and SET NX one-time markers for MFA replay protection."

### M. Key takeaways

- Four Redis uses: limits, jti denylist, user cutoff, one-time markers.
- Fixed window = simple, with known edge bursts.
- Fail closed in production; be careful with proxy headers.

---

## Chapter 22 — Security best practices: implemented vs recommended

### A–C. What, why and the core idea

Security is a list of specific threats with specific defences, plus an honest list of what's missing.

### D. Implemented (✅) with evidence

| # | Practice | Evidence in code | Test |
|---|---|---|---|
| 1 | Argon2id password hashing, 12–128 char policy | [security.py](../backend/app/core/security.py#L17), [schemas/auth.py](../backend/app/schemas/auth.py#L6) | `test_argon2id_hash_and_verify`, `test_password_policy_*` |
| 2 | No account enumeration (register, login, forgot, resend) | `GENERIC_LOGIN_ERROR`, `GENERIC_EMAIL_SENT`, dummy hash | `test_login_failures_are_generic`, `test_registration_validation_and_duplicates` |
| 3 | Short JWTs, pinned algorithm, issuer/audience/type/required claims | `decode_token` | `test_alg_none_rejected`, `test_wrong_claims_rejected`, `test_wrong_signing_key_rejected` |
| 4 | Opaque, hashed, rotating refresh tokens with reuse detection | `refresh_session` | `test_refresh_rotation_*`, `test_concurrent_refresh_*` |
| 5 | Immediate revocation (jti denylist, user cutoff) | [token_store.py](../backend/app/core/token_store.py) | `test_logout_revokes_refresh_and_access_token` |
| 6 | HttpOnly SameSite=Strict refresh cookie, path-scoped; access token in memory only | [cookies.py](../backend/app/api/cookies.py), [api.ts](../frontend/src/lib/api.ts) | `test_cookie_transport_and_csrf` |
| 7 | CSRF double-submit for cookie flows | `refresh_token_from` | same |
| 8 | All one-time tokens hashed, expiring, single-use, row-locked | verify/reset/invite/recovery | `test_email_verification_single_use_and_expiry`, `test_invitation_token_reuse_and_wrong_recipient` |
| 9 | TOTP MFA, encrypted seeds, replay protection | [mfa_service.py](../backend/app/services/mfa_service.py) | `test_mfa_*` |
| 10 | RBAC from the DB on every request, anti-escalation | [deps.py](../backend/app/api/deps.py), [rbac_service.py](../backend/app/services/rbac_service.py) | `test_privilege_escalation_guards`, `test_6_*` |
| 11 | Tenant isolation: query filters + FORCE RLS + composite FK | [session.py](../backend/app/db/session.py), RLS migration | `test_rls.py`, `test_tenant_isolation.py` |
| 12 | Mass-assignment protection (`extra="forbid"`) | `StrictModel` | `test_12_request_tampering_*` |
| 13 | Rate limiting, fail closed in production | [rate_limit.py](../backend/app/core/rate_limit.py) | `test_login_rate_limited`, `test_mfa_login_is_rate_limited` |
| 14 | Security headers (nosniff, DENY framing, Referrer-Policy, Permissions-Policy, COOP, HSTS when secure, CSP + no-store on the API) | [request_context.py](../backend/app/middleware/request_context.py) | — |
| 15 | Request IDs, validated against a strict regex (no log injection) | same | — |
| 16 | TrustedHost + credentialed CORS with an explicit origin list | [main.py](../backend/app/main.py) | — |
| 17 | Production config validation (secret length, MFA key, secure cookies, no `*` CORS) | [config.py](../backend/app/core/config.py#L77-L88) | — |
| 18 | API docs disabled in production | `main.py` | — |
| 19 | Secrets never logged (console email backend omits links; audit details exclude tokens) | [email_service.py](../backend/app/services/email_service.py#L49) | — |
| 20 | Audit trail of security events and authz denials | [audit_service.py](../backend/app/services/audit_service.py) | many |
| 21 | Non-root containers (backend `appuser`, nginx-unprivileged) | Dockerfiles | image build |
| 22 | Open-redirect protection on `?next=` | [nav.ts](../frontend/src/lib/nav.ts) | Playwright invite flow |
| 23 | Static analysis: ruff (incl. bandit `S` rules) + bandit | [pyproject.toml](../backend/pyproject.toml) | CI-style checks |

### E. Defence map

```
Attacker goal            First line                  Second line
───────────────────────  ──────────────────────────  ───────────────────────────────
Guess password           rate limits                 MFA
Steal DB                 hashes / Fernet             no raw tokens to replay
Steal refresh token      HttpOnly + path cookie      rotation + reuse detection
Steal access token       15 min life                 jti / user-cutoff revocation
CSRF                     SameSite=Strict             double-submit token
Read other tenant        tenant-filtered queries     FORCE RLS
Escalate role            validate_grant              own-role / outrank / last-admin guards
Enumerate accounts       generic responses           equal-cost hashing
```

### F–I. Recommended but NOT implemented (⚠️)

| Gap | Why it matters | Suggested approach |
|---|---|---|
| Breached-password check | Stops known-leaked passwords | HaveIBeenPwned k-anonymity range API |
| WebAuthn / passkeys | Phishing-resistant MFA | `py_webauthn` |
| OIDC / SAML SSO | Enterprise requirement | Chapter 15 sketch |
| JWT key rotation (`kid`, JWKS) | Rotate secrets without logging everyone out | Multiple keys, RS256/EdDSA |
| Absolute session lifetime | Sliding refresh never forces re-login | `family_started_at` + max age |
| "Password changed" / "new sign-in" emails | User-visible detection | `email_service` additions |
| Durable job queue for email | `BackgroundTasks` is lost if the process dies; no retries | Celery / RQ / arq + outbox table |
| Argon2 off the event loop | CPU-bound hashing blocks other requests | `asyncio.to_thread` |
| Atomic INCR+EXPIRE | Avoid a TTL-less counter on a crash | Lua script |
| Restrict `--forwarded-allow-ips` | IP spoofing for per-IP limits | Set to the proxy's IP/CIDR |
| Audit log retention and export | Compliance, storage growth | Partitioning, SIEM export |
| `login_attempts` retention | Table grows forever | Scheduled cleanup |
| Email change, account deletion (GDPR) | User rights | New flows with re-auth |
| CAPTCHA / bot detection on signup | Mass fake signups | Turnstile/hCaptcha after N attempts |
| Secret manager | `.env` files in production are risky | Vault / cloud secret manager |
| Dependency and container scanning in CI | Known CVEs | `pip-audit`, `npm audit`, Trivy |

### J. Common mistakes

Claiming "it's secure" without tests, or listing features without the gaps. Interviewers value an honest gap list.

### K. Security notes

See [SECURITY.md](SECURITY.md) for the threat model in the original project docs.

### L. Interview answer

> "I'd group it as: credential security (Argon2id, MFA, no enumeration, rate limits), session
> security (short JWTs, rotating hashed refresh tokens with reuse detection, HttpOnly cookies with
> CSRF, revocation), and authorization security (DB-backed RBAC with escalation guards and two-layer
> tenant isolation with forced RLS), each backed by tests. The gaps I'd prioritise next are
> breached-password checks, passkeys, JWT key rotation and a durable email queue."

### M. Key takeaways

- 23 practices implemented with evidence.
- 16 known gaps, stated honestly.
- Defence in depth: every important attack has two independent lines.

---
---

# PART 6: FRONTEND

---

## Chapter 23 — Frontend architecture

### A. What is it?

A React 19 single-page application (SPA) written in TypeScript, built with Vite, that consumes the API.

### B. Why does the frontend matter for security?

The frontend decides **where tokens live** (memory vs storage), **how refresh happens** (one
request or a stampede), and **what users see**. It is *never* the place where permissions are enforced.

### C. Core concept: the frontend shows, the backend decides

The frontend's permission checks (`can()`, `<Can>`, `RequirePermission`) are **UX only**: they
hide buttons and pages a user can't use. The comment in the code says so directly:

```tsx
/** Hides children unless the user holds the permission (UX only - the API enforces it). */
export function Can({ permission, children }: { permission: string; children: ReactNode }) {
```

### D. How it's organised

| Layer | Files | Responsibility |
|---|---|---|
| Bootstrap | [main.tsx](../frontend/src/main.tsx) | `QueryClient` → `BrowserRouter` → `ToastProvider` → `AuthProvider` → `App` |
| Routing | [App.tsx](../frontend/src/App.tsx) | Public routes, guest-only routes, the `/app` shell with permission-guarded children |
| HTTP | [lib/api.ts](../frontend/src/lib/api.ts) | axios instance, in-memory access token, CSRF header, single-flight refresh, error messages |
| Session | [auth/AuthContext.tsx](../frontend/src/auth/AuthContext.tsx) | `status`, `me`, `can()`, `login`, `completeMfa`, `switchTenant`, `logout`, `logoutAll` |
| Guards | [auth/guards.tsx](../frontend/src/auth/guards.tsx) | `RequireAuth`, `GuestOnly`, `RequirePermission` |
| Server state | TanStack Query in each page | caching, loading and error states, invalidation after mutations |
| UI kit | [components/ui/index.tsx](../frontend/src/components/ui/index.tsx) | Button, Field, PasswordField, Alert, toasts, spinners… |
| Layouts | [components/layout/](../frontend/src/components/layout) | `AuthLayout` (sign-in pages), `AppLayout` (sidebar, org switcher, user menu) |
| Pages | `pages/public/*`, `pages/app/*` | Landing, login, register, email flows, accept invite; overview, members, roles, API keys, audit log, settings, security |

### E. Diagram

```
main.tsx
 └─ QueryClientProvider (staleTime 15 s, no retry on 4xx)
     └─ BrowserRouter
         └─ ToastProvider
             └─ AuthProvider ── on mount: refreshAccessToken() → GET /users/me
                 └─ App routes
                     ├─ /, /verify-email, /reset-password, /accept-invite …   (public)
                     ├─ /login, /register                    <GuestOnly>
                     └─ /app                                 <RequireAuth><AppLayout/>
                          ├─ index → Overview
                          ├─ members   <RequirePermission "memberships:read">
                          ├─ roles     <RequirePermission "roles:read">
                          ├─ api-keys  <RequirePermission "api_keys:create">
                          ├─ audit-logs<RequirePermission "audit_logs:read">
                          ├─ settings  <RequirePermission "settings:read">
                          └─ security  (any signed-in user)

 every page ── useQuery/useMutation ── api (axios) ── /api/v1 (same origin via proxy)
```

### F. Actual code: the query client

[main.tsx](../frontend/src/main.tsx#L11-L20):

```tsx
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      refetchOnWindowFocus: false,
      // Never retry authorization failures; retry transient errors once.
      retry: (count, err) => !(axios.isAxiosError(err) && err.response && err.response.status < 500) && count < 1,
    },
  },
});
```

### G. Line by line

- `staleTime: 15_000`: data counts as fresh for 15 s; navigating back doesn't refetch immediately.
- `retry`: a 4xx (401/403/404/422) is a real answer, so retrying would only hammer the API. Only
  network errors and 5xx are retried, once. (401s are handled separately by the axios interceptor.)

### H–I. Example and behind the scenes

When a Member opens the Overview page, `useQuery(["roles"], …, { enabled: can("roles:read") })`
runs only if they have that permission, so the UI doesn't fire requests that would just return 403.

### J. Common mistakes

- Using frontend checks as security.
- Storing server data in global state by hand (stale data, no invalidation).
- Retrying 401/403 automatically.

### K. Security notes

- No tokens in `localStorage` or `sessionStorage` anywhere (`grep` the source to confirm).
- The production Nginx config sends a strict CSP: `script-src 'self'`, `connect-src 'self'`,
  `frame-ancestors 'none'` ([nginx.conf](../frontend/nginx.conf)). `style-src` allows `'unsafe-inline'` for inline styles.

### L. Interview answer

> "The SPA is React with TypeScript and Vite. TanStack Query manages server state and an axios
> instance handles auth. The access token lives only in a module variable, and the refresh token
> is an HttpOnly cookie the code can't touch. Route guards and a `can()` helper hide what a user
> can't access, but that's purely UX: every permission is enforced by the API."

### M. Key takeaways

- The frontend shows; the backend decides.
- TanStack Query for server state, a context for the session.
- Same-origin through a proxy (Vite in dev, Nginx in Docker).

➡️ Deeper: [FRONTEND_ARCHITECTURE.md](FRONTEND_ARCHITECTURE.md)

---

## Chapter 24 — Login and registration UI

### A. What is it?

The pages that drive Chapters 7–9 and 13–14: [RegisterPage.tsx](../frontend/src/pages/public/RegisterPage.tsx),
[LoginPage.tsx](../frontend/src/pages/public/LoginPage.tsx) and [EmailFlows.tsx](../frontend/src/pages/public/EmailFlows.tsx)
(verify email, resend verification, forgot and reset password).

### B. Why is it more than a form?

The login API has **three outcomes** (authenticated, MFA required, choose a tenant), so the page is
a small state machine.

### C. Core concept: a discriminated-union step

```tsx
type Step =
  | { kind: "credentials" }
  | { kind: "tenant"; tenants: { slug: string; name: string; role: string }[] }
  | { kind: "mfa"; mfaToken: string };
```

TypeScript guarantees that `mfaToken` exists only in the `mfa` step and `tenants` only in the `tenant` step.

### D. How it works

```
[credentials] ─submit─► login(email, pw)
      │                    ├─ authenticated            ─► navigate(next)
      │                    ├─ mfa_required             ─► [mfa] (code or recovery code) ─► completeMfa ─► navigate(next)
      │                    └─ tenant_selection_required─► [tenant] list ─click─► login(email, pw, slug) ─► …
      └─ 403 (unverified) ─► error + "Resend verification email" link
```

Registration posts the form, then shows a "check your inbox" screen (*"It expires in 30 minutes."*),
because the API answers 202 whether the email is new or not.

### E–F. Actual code

[LoginPage.tsx](../frontend/src/pages/public/LoginPage.tsx#L43-L51):

```tsx
  const attempt = (tenantSlug?: string) =>
    run(async () => {
      const result = await login(email, password, tenantSlug);
      if (result.status === "authenticated") navigate(next, { replace: true });
      else if (result.status === "mfa_required") {
        setCode("");
        setStep({ kind: "mfa", mfaToken: result.mfa_token });
      } else setStep({ kind: "tenant", tenants: result.tenants });
    });
```

and the redirect target is sanitised ([nav.ts](../frontend/src/lib/nav.ts)):

```ts
/** Only allow same-app relative redirects (prevents open redirects via ?next=). */
export function safeNext(raw: string | null, fallback = "/app"): string {
  if (!raw) return fallback;
  try {
    const decoded = decodeURIComponent(raw);
    return decoded.startsWith("/") && !decoded.startsWith("//") && !decoded.includes("\\") ? decoded : fallback;
  } catch {
    return fallback;
  }
}
```

### G. Line by line

- `run(...)` wraps every action: clears the error, sets `busy` (button spinner), and on failure uses
  `errorMessage()` to turn FastAPI's `detail` (string or 422 list) into readable text.
- `e.response?.status === 403` marks the "unverified" case and shows a resend link.
- `navigate(next, { replace: true })`: the login page is replaced in history, so "Back" doesn't return to it.
- `safeNext` rejects `//evil.com` (protocol-relative), `https://…` (doesn't start with `/`),
  backslash tricks (`/\evil.com`) and bad encodings.
- The MFA input strips non-digits and limits length to 6; recovery mode needs at least 8 characters.

### H. Practical example

An invitee clicks the email link while signed out: `/accept-invite?token=…` → the page sends them
to `/login?next=%2Faccept-invite%3Ftoken%3D…` → after login, `safeNext` returns them to the invite.
That exact path is a Playwright test ("members: invite by email, invitee accepts…").

### I. Behind the scenes

- Every request carries `X-Token-Transport: cookie`, so the login response sets the cookies and contains no `refresh_token`.
- `autoComplete="username"` / `"current-password"` / `"one-time-code"` help password managers and SMS/OTP autofill.

### J. Common mistakes

- Redirecting to any `?next=` value (open redirect → phishing).
- Showing "email not found".
- Clearing the password field on an MFA step-up (the user has to type it again if they go back).

### K. Security notes

The UI never sees the refresh token. The `mfa_token` is held only in component state, for at most 5 minutes.

### L. Interview answer

> "The login page is a typed state machine for the API's three outcomes: authenticated, MFA
> challenge, or organisation choice. Redirects after login go through a `safeNext` function that
> only allows same-app relative paths, which prevents open redirects."

### M. Key takeaways

- Model multi-step auth as a discriminated union.
- Sanitise `next`.
- Surface server messages; never invent client-side ones that leak information.

---

## Chapter 25 — Authentication state on the client

### A. What is it?

How the SPA knows whether you're signed in, who you are, and what you can do, and keeps that correct across reloads, expiry and tenant switches.

### B. Why is it tricky?

The access token is in memory, so **a reload loses it**. The SPA must restore the session from the
HttpOnly cookie without ever reading it.

### C. Core concept: restore by refreshing

```
page load → status "loading" → POST /auth/refresh (cookie + CSRF header)
   ├─ 200 → token in memory → GET /users/me → status "authenticated"
   └─ 401 → status "anonymous"
```

### D. How it works here

`AuthProvider` state: `status` (`loading` | `authenticated` | `anonymous`) and `me` (the
`/users/me` response: user, current tenant, role, **effective permissions**, all organisations).

| Function | Calls | Then |
|---|---|---|
| `login` | `POST /auth/login` | if authenticated → `acceptTokens` |
| `completeMfa` | `POST /auth/login/mfa` | `acceptTokens` |
| `switchTenant` | `POST /auth/switch-tenant` | `acceptTokens` |
| `acceptTokens(t)` | — | store the token, **`queryClient.clear()`**, reload `me` |
| `logout` / `logoutAll` | `POST /auth/logout(-all)` | `clear()` even if the call fails |
| `can(p)` | — | `me.permissions.includes(p)` |

### E. Diagram

```
             ┌─────────── loading ───────────┐
 mount ─────►│ refreshAccessToken()          │
             └──────┬───────────────┬────────┘
               token│           null│
                    ▼               ▼
          GET /users/me        anonymous ◄──────────────┐
                    │                                    │ logout / refresh failed
                    ▼                                    │ (onSessionExpired → clear)
             authenticated ──── any 401 ─► single-flight refresh ─ ok ─► retry request
```

### F. Actual code

[AuthContext.tsx](../frontend/src/auth/AuthContext.tsx#L41-L67):

```tsx
  const acceptTokens = useCallback(
    async (accessToken: string) => {
      tokenStore.set(accessToken);
      queryClient.clear(); // never show the previous tenant's cached data
      await reloadMe();
    },
    [queryClient, reloadMe],
  );

  // Restore the session on page load from the HttpOnly refresh cookie.
  useEffect(() => {
    setSessionExpiredHandler(clear);
    let cancelled = false;
    (async () => {
      const token = await refreshAccessToken();
      if (cancelled) return;
      if (!token) return setStatus("anonymous");
      try {
        await reloadMe();
      } catch {
        if (!cancelled) clear();
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [clear, reloadMe]);
```

### G. Line by line

- `queryClient.clear()` on every new token: after a **tenant switch**, cached members, roles, etc.
  from the old tenant must never flash on screen. This is a cross-tenant *UI* leak defence.
- `setSessionExpiredHandler(clear)`: lets the non-React axios module tell React "the session is gone".
- `cancelled`: React 19 StrictMode mounts effects twice in development, and this guard ignores the
  stale run. The shared single-flight promise means the two runs still send only one refresh.
- `logout` uses `try { … } finally { clear() }`: the user is logged out locally even if the network call fails.

### H. Practical example

Alice switches from Acme to Globex: `switchTenant("globex-…")` → new access token (`tid` = Globex)
and new refresh cookie (a new family) → cache cleared → `me` reloaded with Globex's role and
permissions → the sidebar re-renders with Globex's allowed items.

### I. Behind the scenes

- Permissions in `me` come from `/users/me`, which reads them from the DB, so they're always current
  when `me` is loaded. If an admin changes your role while you're on a page, the UI updates on the next
  `reloadMe`, but the **API applies the change immediately**.

### J. Common mistakes

- Decoding the JWT in the frontend to get permissions (stale, and the role claim isn't authoritative).
- Not clearing caches on logout or tenant switch.
- Persisting the access token to survive reloads.

### K. Security notes

An XSS bug could still call the API as the user while the tab is open. HttpOnly limits the damage
to the lifetime of the page, not 7 days. A strict CSP is the main defence.

### L. Interview answer

> "The access token lives in memory, so on page load the AuthProvider calls `/auth/refresh` with the
> HttpOnly cookie, then loads `/users/me`, which returns the user, current tenant and effective
> permissions. Any new token, from login, MFA or a tenant switch, clears the query cache so no
> previous tenant's data is ever shown."

### M. Key takeaways

- Restore the session via refresh, not storage.
- `me.permissions` drives the UI; the API drives the truth.
- Clear caches on every identity or tenant change.

---

## Chapter 26 — Dashboard and role-based UI

### A. What is it?

The `/app` area: a sidebar, an organisation switcher, a user menu, and pages for members, roles,
API keys, audit log, organisation settings and personal security (sessions, MFA, password).

### B. Why role-based UI?

Showing buttons that always fail with 403 is bad UX and invites probing. Users should see exactly what they can do.

### C. Core concept: three levels of UI gating

| Level | Mechanism | Example |
|---|---|---|
| Navigation | `NAV` items carry a `permission`; filtered by `can()` | "Audit log" hidden from Members |
| Route | `<RequirePermission permission="…">` → `/app/unauthorized` | typing `/app/audit-logs` as a Member |
| Element | `<Can permission="…">` / `enabled: can(...)` | the "Invite" button needs `memberships:invite` |

### D. Pages and the permissions they need

| Page | Route | Needs | Main API calls |
|---|---|---|---|
| Overview | `/app` | signed in | `/users/me`; members/roles if allowed |
| Members | `/app/members` | `memberships:read` (+ `memberships:invite`/`update`/`remove` for actions) | `/memberships`, `/invitations`, `/roles` |
| Roles & permissions | `/app/roles` | `roles:read` (+ create/update/delete) | `/roles`, `/permissions` |
| API keys | `/app/api-keys` | `api_keys:create` (+ `api_keys:revoke`) | `/api-keys` |
| Audit log | `/app/audit-logs` | `audit_logs:read` | `/audit-logs?limit&offset&event_type` |
| Organization | `/app/settings` | `settings:read` (+ `settings:update`) | `/tenants/current` |
| Security | `/app/security` | signed in | `/auth/sessions`, `/mfa/*`, `/auth/change-password`, `/auth/logout-all` |

### E. Diagram

```
┌──────────────── AppLayout ─────────────────────────────────────────────┐
│ Sidebar (NAV filtered by can())     │ Top bar: org switcher · user menu │
│  • Overview                         ├───────────────────────────────────┤
│  • Members         memberships:read │  <Outlet/> (the current page)     │
│  • Roles           roles:read       │   └─ <Can "memberships:invite">   │
│  • API keys        api_keys:create  │        <Button>Invite</Button>    │
│  • Audit log       audit_logs:read  │      </Can>                       │
│  • Organization    settings:read    │                                   │
└─────────────────────────────────────┴───────────────────────────────────┘
```

### F. Actual code

[AppLayout.tsx](../frontend/src/components/layout/AppLayout.tsx#L23-L38) (the nav definition, L23-L38) and the filter:

```tsx
type NavItem = { to: string; label: string; icon: LucideIcon; permission?: string };

const NAV: { section: string; items: NavItem[] }[] = [
  { section: "Workspace", items: [{ to: "/app", label: "Overview", icon: LayoutDashboard }] },
  {
    section: "Administration",
    items: [
      { to: "/app/members", label: "Members", icon: Users, permission: "memberships:read" },
      { to: "/app/roles", label: "Roles & permissions", icon: ShieldHalf, permission: "roles:read" },
      { to: "/app/api-keys", label: "API keys", icon: KeyRound, permission: "api_keys:create" },
      { to: "/app/audit-logs", label: "Audit log", icon: ScrollText, permission: "audit_logs:read" },
      { to: "/app/settings", label: "Organization", icon: Building2, permission: "settings:read" },
    ],
  },
  { section: "Account", items: [{ to: "/app/security", label: "Security", icon: ShieldCheck }] },
];

// inside the component
const items = group.items.filter((i) => !i.permission || can(i.permission));
```

Guards ([guards.tsx](../frontend/src/auth/guards.tsx#L30-L33)):

```tsx
export function RequirePermission({ permission, children }: { permission: string; children: ReactNode }) {
  const { can } = useAuth();
  return can(permission) ? <>{children}</> : <Navigate to="/app/unauthorized" replace />;
}
```

### G. Line by line

- One permission list drives both the sidebar and the routes, so they stay consistent.
- `RequireAuth` shows a spinner while `status === "loading"`, which avoids a flash of the login page on reload.
- Mutations call `qc.invalidateQueries({ queryKey: [...] })`, so lists refresh after invite, revoke, etc.

### H. Practical example

| User | Sees in the sidebar |
|---|---|
| Admin | Overview, Members, Roles & permissions, API keys, Audit log, Organization, Security |
| Member (4 read permissions) | Overview, Members, Roles & permissions, Organization, Security (read-only; no invite/edit buttons) |
| Custom "Support" with only `memberships:read` | Overview, Members, Security |

### I. Behind the scenes

- The audit log page uses `placeholderData: keepPreviousData` for smooth pagination.
- New API keys are shown **once** in a dialog with a copy button. After closing it, only the prefix is visible.
- Recovery codes are shown once after MFA setup.

### J. Common mistakes

- Hiding the page but still fetching its data (a 403 storm).
- Forgetting the route guard (a deep link shows a broken page).
- Duplicated permission logic in many components.

### K. Security notes

Even if someone edits the JavaScript to show every page, every call returns 403 and is written to
the audit log as `authz.denied`.

### L. Interview answer

> "The dashboard gates the UI at three levels: navigation items filtered by permission, route
> guards that redirect to an unauthorized page, and element-level `<Can>` wrappers for action
> buttons, all driven by the effective permissions from `/users/me`. It's only UX; the API enforces
> the same codes and audits denials."

### M. Key takeaways

- Nav, route and element gating, all from one permission list.
- Show secrets once.
- UI gating is never security.

---
---

# PART 7: RUNNING IT FOR REAL

---

## Chapter 27 — Docker

### A. What is it?

Containers package each service with its dependencies. **Docker Compose** describes the whole stack in
[docker-compose.yml](../docker-compose.yml).

### B. Why?

The same Postgres 17, Redis 7.4 and Mailpit versions on every machine, one command to start, and images ready for deployment.

### C. Core concept: two profiles

| Command | Starts | Use |
|---|---|---|
| `docker compose up -d postgres redis mailpit` | infrastructure only | local development (API and UI on the host with hot reload) |
| `docker compose --profile app up -d --build` | infrastructure + `backend` + `frontend` | full stack in containers, production-like |

### D. Services

| Service | Image | Host port | Notes |
|---|---|---|---|
| postgres | `postgres:17-alpine` | `127.0.0.1:5433` | named volume `postgres_data`; `pg_isready` healthcheck |
| redis | `redis:7.4-alpine` | `127.0.0.1:6379` | `--appendonly yes` (AOF persistence); `redis-cli ping` healthcheck |
| mailpit | `axllent/mailpit:v1.27` | `127.0.0.1:1025`, `127.0.0.1:8025` | catches all SMTP |
| backend | built from [backend/Dockerfile](../backend/Dockerfile) | `127.0.0.1:8000` | waits for healthy postgres/redis; `RUN_MIGRATIONS=true`; healthcheck on `/health/ready` |
| frontend | built from [frontend/Dockerfile](../frontend/Dockerfile) | `127.0.0.1:8080` | Nginx serves the SPA and proxies `/api` to `backend:8000` |

All ports are bound to **127.0.0.1**, so they aren't reachable from the network.

### E. Diagram

```
host 127.0.0.1
 :8080 ─► frontend (nginx-unprivileged) ── /api, /health ──► backend:8000 (uvicorn, appuser)
 :8000 ─────────────────────────────────────────────────────► backend ──► postgres:5432 (volume)
 :5433 ─► postgres                                                     ├─► redis:6379   (volume)
 :6379 ─► redis                                                        └─► mailpit:1025
 :8025 ─► mailpit UI
```

### F. Actual code

[backend/Dockerfile](../backend/Dockerfile):

```dockerfile
FROM python:3.14-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh \
    && useradd --system --uid 10001 --no-create-home appuser
USER appuser
EXPOSE 8000
HEALTHCHECK ... CMD python -c "... urlopen('http://127.0.0.1:8000/health/live' ...)"
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header"]
```

*(The ENV line is joined and the healthcheck shortened here; see the file.)*

[docker-entrypoint.sh](../backend/docker-entrypoint.sh):

```sh
if [ "${RUN_MIGRATIONS:-false}" = "true" ]; then
  echo "Applying database migrations..."
  alembic upgrade head
fi
exec "$@"
```

### G. Line by line

- `requirements.txt` is copied **before** the code, so the dependency layer stays cached when only the code changes.
- `useradd … appuser` + `USER appuser`: the process doesn't run as root.
- `--no-server-header`: doesn't advertise the server software.
- `exec "$@"`: Uvicorn becomes PID 1 and receives SIGTERM directly (clean shutdown).
- Migrations at startup are fine for **one** instance. The script's own comment says to run them as a separate release step when there are several replicas.
- The frontend Dockerfile is **multi-stage**: `node:24-alpine` runs `npm ci` and `npm run build`, then only `dist/` is copied into `nginx-unprivileged`, with no Node or source code in the final image.

### H. Practical example

```bash
docker compose --profile app up -d --build
docker compose ps                       # wait for "healthy"
docker compose logs -f backend          # watch the migrations, then uvicorn
open http://localhost:8080
```

### I. Behind the scenes

- Compose overrides `DATABASE_URL` and `REDIS_URL` to the service hostnames (`postgres`, `redis`), so the `.env` values for local development don't matter inside containers.
- `TRUSTED_HOSTS` includes `backend` so Nginx → API requests with `Host: localhost` or `backend` pass.
- `docker compose down` keeps the volumes; `down -v` **deletes** all data.

### J. Common mistakes

- Running the app container as root.
- `COPY . .` before installing dependencies (no layer caching).
- Publishing the database on `0.0.0.0`.
- Baking secrets into the image (here they come from `env_file: .env` at runtime).

### K. Security notes

⚠️ Images are pinned to minor tags (`postgres:17-alpine`), not digests. There's no image vulnerability
scan in this repo. Recommended: pin digests and add Trivy or Grype.

### L. Interview answer

> "Compose runs Postgres, Redis and Mailpit for development, and a profile adds the API and the
> Nginx-served SPA. The API image is a slim Python image running as a non-root user with health
> checks and optional migrations on start. The frontend is a multi-stage build that ships only static
> files on unprivileged Nginx, which also proxies the API so the cookies stay same-origin."

### M. Key takeaways

- Two profiles: infrastructure only, or the full stack.
- Non-root, health-checked, localhost-bound.
- Migrations on start only for single-instance setups.

---

## Chapter 28 — Testing strategy

### A. What is it?

Four layers of automated tests plus static analysis, each answering a different question.

| Layer | Tool | Files | Question |
|---|---|---|---|
| Unit | pytest | [tests/unit/test_security.py](../backend/tests/unit/test_security.py) (9 test functions, parametrised) | Are the crypto and JWT primitives correct? |
| Integration | pytest + httpx `ASGITransport`, **real Postgres + Redis** | [test_auth_flows.py](../backend/tests/integration/test_auth_flows.py), [test_mfa_and_api_keys.py](../backend/tests/integration/test_mfa_and_api_keys.py) | Do the HTTP flows behave correctly end to end inside the app? |
| Security | pytest, raw SQL as `saas_app` | [test_rls.py](../backend/tests/security/test_rls.py), [test_tenant_isolation.py](../backend/tests/security/test_tenant_isolation.py) | Can tenant A ever touch tenant B? Can anyone escalate? |
| Live smoke | httpx script vs running servers + Mailpit | [scripts/smoke_e2e.py](../backend/scripts/smoke_e2e.py) | Does the deployed stack work, with real SMTP and the proxy? |
| Browser E2E | Playwright (local Chrome) | [frontend/e2e/app.spec.ts](../frontend/e2e/app.spec.ts) (9 tests) | Can a real user complete the journeys in the UI? |
| Static | ruff (incl. `S` = bandit rules, `ASYNC`), bandit, `tsc`, oxlint | config in [pyproject.toml](../backend/pyproject.toml) | Bugs and insecure patterns without running code |

**Last recorded results** ([FINAL_REPORT.md](FINAL_REPORT.md)): pytest **61/61 passed, 89% line
coverage**; live smoke **76/76**; Playwright **9/9**; ruff and bandit clean; `tsc` and the Vite build
clean. These numbers come from that run. Re-run the suites to confirm them for your checkout.

### B. Why real Postgres and Redis instead of mocks?

The most important properties (RLS, `FOR UPDATE` locks, unique-index races, `SET NX`) **only exist in
the real systems**. A mocked database would pass tests while the real one leaked data.

### C. Core concept: an isolated test database

[conftest.py](../backend/tests/conftest.py):

```python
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
        ...
    }
)
```

- The database name gets `_test` appended (`saas_auth` → `saas_auth_test`), and the suite **refuses to
  run** otherwise. Your development data is never touched. (The `_test` database must exist; create it once.)
- Redis DB **15** is used and `FLUSHDB` is run before each test.
- `alembic upgrade head` runs at session start, so tests run against the real migrations, RLS included.
- Tables are truncated once per session (except `alembic_version` and the seeded `permissions`).
- `EMAIL_BACKEND=memory`: emails go to a list; `last_email_token()` reads the tokens from it.
- The httpx client uses a fixed client address (`203.0.113.10`, a documentation IP range) so the per-IP rate limits are deterministic.

### D. How a typical integration test reads

From [test_auth_flows.py](../backend/tests/integration/test_auth_flows.py#L141-L161):

```python
async def test_refresh_rotation_replay_and_family_revocation(client, db_exec):
    acct = await signup(client, "rot")
    r1 = await client.post(f"{API}/auth/refresh", json={"refresh_token": acct.refresh})
    assert r1.status_code == 200
    new = r1.json()["refresh_token"]
    assert new != acct.refresh
    rows = await db_exec(
        "SELECT count(DISTINCT family_id), count(*) FROM refresh_tokens rt "
        "JOIN users u ON u.id=rt.user_id WHERE u.email=:e",
        e=acct.email,
    )
    assert rows[0] == (1, 2)  # same family, chained

    replay = await client.post(f"{API}/auth/refresh", json={"refresh_token": acct.refresh})
    assert replay.status_code == 401
    # replay revoked the whole family -> the legitimately rotated token is dead too
    assert (await client.post(f"{API}/auth/refresh", json={"refresh_token": new})).status_code == 401
    events = await db_exec(
        "SELECT event_type FROM audit_logs WHERE event_type='auth.refresh_token_reuse_detected'"
    )
    assert events
```

Pattern: **act through the API, assert through the API *and* the database.** `db_exec` uses a
superuser engine, so assertions see every row regardless of RLS.

### E. Test map (by feature)

```
Registration ── test_registration_creates_tenant_admin_and_hashed_token, …validation_and_duplicates
Email ───────── …single_use_and_expiry, test_concurrent_verification_has_one_winner, …resend_invalidates_old_link
Login ───────── test_login_failures_are_generic, test_login_rate_limited, test_multi_tenant_login_requires_selection
Refresh ─────── …rotation_replay_and_family_revocation, …grace_window…, test_concurrent_refresh_yields_single_rotation
Logout ──────── test_logout_revokes_refresh_and_access_token, test_logout_all_and_session_management
Passwords ───── test_change_password_policy_and_revocation, test_password_reset_flow
Cookies ─────── test_cookie_transport_and_csrf
MFA ─────────── test_mfa_enrollment_and_login_challenge, …disable_requires_password_and_factor, test_mfa_login_is_rate_limited
API keys ────── …lifecycle_scopes_and_revocation, …cannot_exceed_creator_permissions
RLS ─────────── 7 tests in test_rls.py
Isolation ───── test_1 … test_12, invitation reuse/wrong recipient, escalation guards, last admin, concurrent no-leak
JWT/crypto ──── test_security.py
```

### F–G. Commands

```bash
cd backend
pytest                          # all
pytest tests/security -v        # just isolation and RLS
pytest --cov=app --cov-report=term-missing
ruff check app tests && ruff format --check app tests
bandit -c pyproject.toml -r app

cd ../frontend
npm run typecheck && npm run lint && npm run build
npx playwright test             # needs the API on :8000, Vite on 127.0.0.1:5173, Mailpit on :8025

python backend/scripts/smoke_e2e.py http://127.0.0.1:5173 http://127.0.0.1:8025   # from the repo root
```

### H. Practical example: what Playwright covers

1. The landing page and the 404 page.
2. Register → verify via the emailed link → sign in → the session survives a reload.
3. Create a custom role with permission checkboxes.
4. Invite by email → the invitee accepts → gets limited access.
5. Create an API key (shown once) and revoke it.
6. Enrol MFA with the QR/secret → sign in with a TOTP code.
7. Sessions, audit log, settings, then sign out everywhere.
8. Forgot password → emailed link → reset → sign in with the new password.
9. Mobile layout: the collapsible sidebar.

### I. Behind the scenes

- Playwright reads emails from Mailpit's HTTP API, so the real SMTP path is exercised.
- `workers: 1`, `fullyParallel: false`: the flows share rate-limit counters and one database.

### J. Common mistakes

- Testing RLS while connected as a superuser (always passes).
- Mocking the DB for concurrency tests.
- Asserting only status codes, not DB state (e.g. that *both* tokens are revoked).
- Running tests against the development database.

### K. Security notes

The security suite is effectively a **regression test for the threat model**. Every finding fixed in
[FINAL_REPORT.md](FINAL_REPORT.md) has a test that would fail if it came back.

### L. Interview answer

> "Tests run against real Postgres and Redis on an isolated `_test` database that the suite refuses to
> run without. There are unit tests for the JWT and crypto primitives; integration tests for every
> auth flow, including concurrency races; a security suite that checks RLS with raw SQL as the app role
> and attempts cross-tenant and escalation attacks through the API; and Playwright tests driving Chrome
> through nine real user journeys with emails read from Mailpit."

### M. Key takeaways

- Use real infrastructure for security properties.
- Assert on both API responses and DB state.
- The security suite encodes the threat model.

➡️ Deeper: [TESTING_AND_DEPLOYMENT.md](TESTING_AND_DEPLOYMENT.md)

---

## Chapter 29 — The full end-to-end journey (15 steps)

Follow one realistic story through every layer. **Alice** founds Acme; **Bob** joins as a member.

### The 15 steps

| # | Actor and action | Endpoint | Key effects |
|---|---|---|---|
| 1 | Alice registers "Acme" | `POST /auth/register` | tenant, user, Admin+Member roles, Admin membership, verification-token hash; 202 |
| 2 | The verification email arrives | (BackgroundTasks → SMTP → Mailpit) | link `/verify-email?token=…` |
| 3 | Alice clicks the link | `POST /auth/verify-email` | row-locked; `is_email_verified = true`; token used |
| 4 | Alice signs in | `POST /auth/login` (cookie transport) | access JWT (15 min) in memory; refresh + CSRF cookies; refresh family F1 |
| 5 | The dashboard loads | `GET /users/me` | `require` chain → RLS tenant = Acme → permissions (17) |
| 6 | Alice creates role "Support" | `POST /roles` | `validate_grant` ⊆ Alice's permissions; audit `role.created` |
| 7 | Alice invites bob@example.com as Support | `POST /invitations` | invitation (hash, 7 days); email; audit `membership.invited` |
| 8 | Bob registers (his own org) and verifies | `/auth/register`, `/auth/verify-email` | Bob is Admin of "Bob's org" |
| 9 | Bob opens the invite link and signs in | `/login?next=/accept-invite…` → `POST /invitations/accept` | email must match; membership Bob → Support in Acme |
| 10 | Bob signs in again, picks Acme | `POST /auth/login` → `tenant_selection_required` → with `tenant_slug` | access token `tid = Acme`, Support permissions only |
| 11 | Bob tries the audit log | `GET /audit-logs` | 403 + audit `authz.denied` (the UI already hides it) |
| 12 | Alice enables MFA | `/mfa/setup` → `/mfa/verify-setup` | encrypted seed; 8 hashed recovery codes |
| 13 | 15 minutes pass; Alice clicks around | 401 → single-flight `POST /auth/refresh` | F1 rotates R1 → R2; requests retried transparently |
| 14 | Alice creates an API key for CI | `POST /api-keys` | `ak_live_….…` shown once; scopes ∩ Alice's permissions |
| 15 | Alice signs out everywhere | `POST /auth/logout-all` | all refresh tokens revoked; Redis cutoff; cookies cleared |

### The full sequence diagram

```
 Alice(browser)        SPA                API(FastAPI)                 Postgres                 Redis        Mailpit
   │                    │                     │                            │                       │             │
 1 │─ fill form ───────►│─POST /auth/register►│ rl:register:{ip} INCR ────────────────────────────►│             │
   │                    │                     │ set_system_context ───────►│                       │             │
   │                    │                     │ INSERT tenant,user,roles,  │                       │             │
   │                    │                     │  role_perms,membership,    │                       │             │
   │                    │                     │  verif_token(hash),audit ─►│ COMMIT                │             │
   │                    │◄──── 202 ───────────│                            │                       │             │
 2 │                    │                     │ BackgroundTask: SMTP ─────────────────────────────────────────────►│ "Verify…"
 3 │─ click link ──────►│─POST /verify-email─►│ SELECT token FOR UPDATE ──►│ is_email_verified=true│             │
   │                    │◄──── 200 ───────────│                            │                       │             │
 4 │─ email+password ──►│─POST /auth/login───►│ rl:login-ip, rl:login:{ip}:{h} ───────────────────►│             │
   │                    │  X-Token-Transport  │ argon2 verify; memberships►│                       │             │
   │                    │                     │ INSERT refresh R1(fam F1) ►│ login_attempt, audit  │             │
   │                    │◄ 200 {access A1} + Set-Cookie refresh_token(HttpOnly), csrf_token          │             │
 5 │                    │─GET /users/me (A1)─►│ decode A1; jti/user cutoff? ──────────────────────►│             │
   │                    │                     │ set_tenant_context(Acme); membership/role/perms ►  │             │
   │◄── dashboard ──────│◄──── me ────────────│                            │                       │             │
 6 │─ new role ────────►│─POST /roles────────►│ require_permission(roles:create); validate_grant   │             │
   │                    │                     │ INSERT role + role_perms (RLS: Acme) ─────►│ audit role.created  │
 7 │─ invite Bob ──────►│─POST /invitations──►│ get_tenant_role; validate_grant; INSERT inv►│        │             │
   │                    │                     │ BackgroundTask ───────────────────────────────────────────────────►│ "Invited to Acme"
 8 Bob: register + verify (as steps 1–3; Bob becomes Admin of his own org)
 9 Bob: /accept-invite?token → not signed in → /login?next=… → login → safeNext → POST /invitations/accept
   │                    │                     │ system ctx: SELECT invitation FOR UPDATE; email matches?
   │                    │                     │ tenant ctx Acme: INSERT membership(Bob→Support); status=accepted
10 Bob: POST /auth/login → {tenant_selection_required:[Acme, Bob's org]} → login with tenant_slug=acme-… → A(tid=Acme)
11 Bob: GET /audit-logs → require_permission(audit_logs:read) missing → audit authz.denied → 403
12 │─ enable MFA ──────►│─POST /mfa/setup────►│ pyotp secret → Fernet ────►│ mfa_methods(unverified)│            │
   │─ code ────────────►│─POST /mfa/verify-setup►│ verify; SET NX mfa:used ───────────────────────►│             │
   │                    │                     │ mfa_enabled=true; 8 recovery hashes ►│              │             │
13 │  (A1 expired)      │─GET /memberships───►│ 401 ──────────────────────────────────────────────────────────────
   │                    │ single-flight ─POST /auth/refresh (cookie R1 + X-CSRF-Token)               │             │
   │                    │                     │ CSRF ok; SELECT R1 FOR UPDATE; checks; INSERT R2(F1); R1.revoked,→R2
   │                    │◄ 200 {A2} + Set-Cookie R2│                       │                       │             │
   │                    │─ retry GET /memberships (A2) ─► 200                                         │             │
14 │─ create key ──────►│─POST /api-keys─────►│ require api_keys:create + user session; validate_grant scopes
   │◄─ key shown once ──│◄ 201 {api_key}──────│ INSERT api_key(prefix, sha256 secret) ─►│ audit api_key.created │
15 │─ sign out all ────►│─POST /auth/logout-all►│ UPDATE refresh_tokens SET revoked_at … ►│                      │
   │                    │                     │ SET revoked:user:{alice}=now EX 960 ─────────────────►│             │
   │                    │◄ 200 + clear cookies│ audit auth.logout_all ────►│                       │             │
   │◄── login page ─────│ clear(): token=null, queryClient.clear()                                    │             │
```

### What the database looks like at the end (simplified)

```
tenants:            Acme, Bob's org
users:              alice (mfa_enabled=true), bob
roles (Acme):       Admin*, Member*, Support            (* system)
tenant_memberships: alice→Admin@Acme, bob→Admin@Bob's org, bob→Support@Acme
invitations:        bob@example.com → Support, status=accepted
refresh_tokens:     Alice F1: R1(revoked,→R2), R2(revoked at logout-all); Bob: active families
api_keys:           Acme "CI" (active)
audit_logs:         auth.registered, auth.email_verified, auth.login_succeeded, role.created,
                    membership.invited, membership.accepted, authz.denied, mfa.enabled,
                    api_key.created, auth.logout_all, …
Redis:              revoked:user:{alice} (expires in 16 min), rl:* counters
```

Want to run it yourself? Follow the README's "How to run it", then do these steps in the UI with
Mailpit open in another tab.

---

## Chapter 30 — Production operations

> ⚠️ This project has been **tested locally and in Docker**, not deployed to a real production
> environment. Treat this chapter as the operational design plus a checklist, not as evidence of production readiness.

### A–B. What and why

Running the service safely: configuration, deployment order, monitoring, incident response.

### C. Configuration that **must** change for production

| Setting | Required value | Enforced at startup? |
|---|---|---|
| `APP_ENV` | `production` | — |
| `JWT_SECRET_KEY` | ≥ 32 random chars (64 recommended) | ✅ |
| `MFA_ENCRYPTION_KEY` | a Fernet key | ✅ |
| `COOKIE_SECURE` | `true` (HTTPS only) | ✅ |
| `CORS_ORIGINS` | exact origins, no `*` | ✅ |
| `TRUSTED_HOSTS` | your real hostnames | — |
| `DATABASE_URL` | a **non-superuser** role, ideally the app role directly | — |
| `EMAIL_BACKEND` | `smtp` with real credentials, `SMTP_STARTTLS=true` | — |
| `FRONTEND_URL` | the public HTTPS URL (used in email links) | — |
| Uvicorn `--forwarded-allow-ips` | the proxy's IP/CIDR, not `*` | — |

In production the app also: hides `/docs` and `/openapi.json`, fails **closed** when Redis is down
(rate limits, revocation), and sends HSTS when `COOKIE_SECURE=true`.

### D. Deployment order

```
1. Back up the database
2. alembic upgrade head            ← a separate release step (not RUN_MIGRATIONS) with >1 replica
3. Roll out the new backend image  ← readiness probe: /health/ready (DB + Redis)
4. Roll out the frontend image
5. Smoke test (scripts/smoke_e2e.py against staging)
```

### E. Health endpoints

| Endpoint | Checks | Use as |
|---|---|---|
| `/health`, `/health/live` | the process answers | liveness probe |
| `/health/ready` | `SELECT 1` + Redis `PING` → 200 `ready` / 503 `not_ready` | readiness probe |

### F. Logging and tracing

- Log format: `asctime | level | req=<request_id> | logger | message` ([logging.py](../backend/app/core/logging.py)).
- Every response has `X-Request-ID`. A client-supplied ID is reused only if it matches `^[A-Za-z0-9._-]{1,64}$`.
- A 500 response includes `request_id`, so support can find the log line.
- ⚠️ Logs are plain text, not JSON, and there are no metrics (Prometheus) or tracing (OpenTelemetry). **Not implemented.**

### G. Security monitoring (what to alert on)

| Event in `audit_logs` | Meaning |
|---|---|
| `auth.refresh_token_reuse_detected` | Possible token theft. Investigate the user |
| bursts of `auth.login_failed` / `login_attempts` failures | Credential stuffing |
| `authz.denied` spikes from one user | Probing |
| `auth.mfa_failed` repeated | Second-factor guessing |
| `auth.registration_duplicate` bursts | Enumeration attempts |

The in-app audit viewer (`GET /audit-logs`, `audit_logs:read`) shows **tenant-scoped** events only.
User-level events with `tenant_id = NULL` (e.g. `auth.email_verified`, `mfa.enabled`, `auth.logout_all`)
are only visible with direct database access.

### H. Incident runbook (practical)

| Incident | Action |
|---|---|
| A user's account is compromised | Reset their password (revokes everything) or call logout-all for them; check the audit log |
| JWT secret leaked | Rotate `JWT_SECRET_KEY` and restart → every access token and MFA challenge is invalid at once; refresh tokens (opaque, DB) still work, so users get new JWTs automatically. ⚠️ No graceful dual-key rotation |
| MFA key leaked | ⚠️ No re-encryption tool. Rotating `MFA_ENCRYPTION_KEY` makes existing seeds undecryptable; users would need to re-enrol |
| Redis down | Production returns 503 on rate-limited and revocation-checked paths (by design) |
| A tenant must be blocked | `UPDATE tenants SET is_active=false` → its users get 403 immediately and refresh fails |

### I. Scaling notes

- Stateless API processes: scale horizontally behind a load balancer, with **shared** Postgres and Redis.
- DB pool: `pool_size=10, max_overflow=20` per process, so size Postgres `max_connections` to match.
  With PgBouncer in **transaction** mode the transaction-local RLS settings are fine, but the
  session-level `SET ROLE` done on connect is not reliable. In that setup, connect directly as the
  non-superuser app role (not verified in this repo).
- ⚠️ Argon2 on the event loop limits login throughput per process. Use more workers or move hashing to a thread.

### J. Common mistakes

- Running migrations on every replica's startup at the same time.
- Treating `/health/live` as readiness.
- Forgetting `COOKIE_SECURE`, which means the refresh cookie goes over HTTP.

### K. Security notes

Secrets come from the environment. ⚠️ No secret-manager integration. In production, inject them from
a vault or your platform's secret store, never from a committed file.

### L. Interview answer

> "For production you set APP_ENV=production, and the app refuses to start without a strong JWT
> secret, an MFA encryption key, secure cookies and explicit CORS origins. Migrations run as a release
> step, the readiness probe checks Postgres and Redis, and Redis failures fail closed. Every log line
> and error carries a request ID, and the audit log gives us security signals like refresh-token
> reuse. I'd be upfront that it's been verified locally and in Docker, not run under real production load."

### M. Key takeaways

- Startup validation stops the most dangerous misconfigurations.
- Use live vs ready probes correctly.
- Be honest about what's been verified.

---
---

# PART 8: INTERVIEW PREPARATION

> **Honesty rule:** describe what the repository proves. Say "this project implements…" and explain
> the design. Don't claim production traffic, team size, users or metrics that don't exist. When
> asked about a gap (SSO, passkeys, key rotation), say it's not implemented and how you'd add it. That
> answer scores better than bluffing.

---

## Chapter 31 — Explaining the project (2 / 5 / 10 minutes)

### The 2-minute version (elevator pitch)

> "It's a multi-tenant authentication and authorization platform, the identity layer a SaaS product
> sits on. The backend is FastAPI with async SQLAlchemy on PostgreSQL, plus Redis; the frontend is
> React with TypeScript.
>
> On the **authentication** side: registration creates an organisation atomically and doesn't reveal
> whether an email exists. Passwords use Argon2id. There's email verification, password reset, and
> optional TOTP MFA with recovery codes. Sessions use a 15-minute JWT access token plus an opaque
> refresh token that rotates on every use. If an old refresh token is replayed, we revoke the whole
> token family, which detects theft. In the browser the refresh token lives in an HttpOnly,
> SameSite=Strict cookie with CSRF protection, and the access token only in memory.
>
> On the **authorization** side: each organisation has roles built from 17 permission codes, checked
> on every request from the database, never from the token, with guards against privilege escalation.
> Tenant isolation is enforced twice: in the queries, and by PostgreSQL Row-Level Security through a
> non-bypass database role.
>
> It's backed by 61 backend tests against real Postgres and Redis, including concurrency and
> cross-tenant attack tests, plus Playwright browser tests."

### The 5-minute version (structure)

1. **Problem (30 s):** SaaS apps need secure identity and strict tenant separation. The common failures are leaked sessions and cross-tenant data access.
2. **Architecture (60 s):** SPA → same-origin proxy → FastAPI (thin routers, auth dependencies, services) → Postgres with RLS + Redis. Draw the Chapter 2 diagram.
3. **Session design (90 s):** the access/refresh split, rotation, family reuse detection, the row lock, the 5-second grace window, cookie + CSRF, the frontend single-flight refresh, and revocation via the Redis jti denylist and per-user cutoff.
4. **Authorization (60 s):** `require_permission` → AuthContext → permissions from the DB; anti-escalation rules; the last-Admin guard.
5. **Isolation (45 s):** two walls; the transaction-local `set_config`, which is pool-safe; fail-closed by default; the explicit bypass for auth flows.
6. **Quality and honesty (15 s):** the test layers and the known gaps (no SSO, no passkeys, no JWT key rotation).

### The 10-minute version (deep dive with a whiteboard)

Use the 5-minute structure and add:

- **A walkthrough of the refresh code** (Chapter 11, section F): why commit before raising, why `replaced_by_id` gates the grace window.
- **RLS internals:** `ENABLE` vs `FORCE`, why superusers bypass it, `NULLIF(current_setting(…, true), '')::uuid` failing closed, the raw-SQL tests.
- **One bug story:** the final pass found that duplicate registration returned 409 (enumeration),
  changed it to an identical 202 plus an "account exists" email, and added a test. Playwright also
  caught `GuestOnly` ignoring `?next=`, which broke invitation links. *(Both are documented in
  [FINAL_REPORT.md](FINAL_REPORT.md).)*
- **Trade-offs:** DB reads per request (instant revocation) vs pure stateless JWTs; fixed-window vs sliding rate limits; HS256 vs RS256.
- **What's next:** breached-password check, passkeys, `kid`-based key rotation, a durable email queue, an absolute session lifetime.

### Whiteboard checklist

```
[Browser]──same origin──[Proxy]──[FastAPI: middleware → deps → services]──[Postgres + RLS]
     memory: access JWT                     require_permission                └──[Redis: rl, denylist, NX]
     HttpOnly: refresh cookie               AuthContext(tenant, perms)
```

➡️ More drills and STAR stories: [INTERVIEW_PREPARATION.md](INTERVIEW_PREPARATION.md)

---

## Chapter 32 — Interview questions and answers (100+)

Answers are short on purpose: say them, then offer to go deeper.

### Project and architecture (1–10)

**1. What does the project do?**
It's the identity layer for a multi-tenant SaaS: sign-up into organisations, login with MFA, session management, per-tenant RBAC, API keys and audit logging, with database-enforced tenant isolation.

**2. Why a monolith rather than microservices?**
One deployable unit is simpler to secure and test; auth logic changes together. The layers (routers, dependencies, services) keep it modular. It could be split later, but there was no scaling reason to.

**3. Describe the backend layers.**
Endpoints parse input and shape output; dependencies authenticate and authorize; services hold the business rules and raise domain errors; models map tables. Services don't know about HTTP.

**4. What's the most important file?**
`app/api/deps.py`. It turns every request into an `AuthContext` (who, which tenant, which permissions) or rejects it.

**5. Why is the frontend served from the same origin as the API?**
So a `SameSite=Strict`, path-scoped HttpOnly cookie can carry the refresh token, and CORS isn't needed for the browser. Vite proxies in development and Nginx in Docker.

**6. Why FastAPI?**
Async I/O, dependency injection that maps neatly to auth guards, Pydantic validation, and OpenAPI generation.

**7. Why PostgreSQL specifically?**
Row-Level Security, plus `SELECT … FOR UPDATE` row locks and reliable unique constraints for races.

**8. What is Redis used for?**
Rate-limit counters, the access-token denylist (`jti`), per-user revocation cutoffs, and one-time markers (TOTP replay, MFA challenge reuse).

**9. What happens if Redis goes down?**
In production the API fails closed: rate-limited and revocation-checked paths return 503. In development it fails open with a warning.

**10. What's not implemented?**
OAuth/OIDC SSO, passkeys/WebAuthn, email change, account deletion, a durable job queue, JWT key rotation, an absolute session lifetime, and endpoints for the `users:create/update/delete` permissions.

### Passwords and registration (11–20)

**11. How are passwords stored?**
Argon2id via pwdlib's recommended parameters. The hash string includes the algorithm, parameters and salt.

**12. Why Argon2id over bcrypt?**
It's memory-hard (expensive for GPU/ASIC attacks), it's OWASP's first choice, and it has no 72-byte input truncation.

**13. What's the password policy?**
12–128 characters; under 16 characters it needs 3 of 4 character classes; at least 5 distinct characters. Enforced server-side by a Pydantic validator.

**14. Why a maximum length?**
To bound Argon2 work: multi-megabyte passwords could be a CPU DoS.

**15. How do you avoid account enumeration on sign-up?**
Always 202 with the same body. For an existing email we still hash the password (same timing), audit it, and email the real owner "you already have an account".

**16. What happens in the registration transaction?**
Tenant, user, Admin and Member roles with their permissions, the Admin membership, the verification-token hash and an audit event, all committed together.

**17. Two people register the same email at the same moment. What happens?**
The unique index on `users.email` lets one commit; the other gets an `IntegrityError`, rolls back, and returns the same 202.

**18. Why normalise emails to lowercase, and why also a CHECK constraint?**
To prevent duplicate accounts that differ only by case. The constraint guarantees it even if some code path forgets.

**19. How long does a verification link last? Can it be reused?**
30 minutes; single-use; the row is locked on consumption; resending invalidates older links.

**20. Why is the verification token not a JWT?**
It has to be single-use and revocable, which needs server state anyway. A random token plus a hash is simpler and can't be decoded.

### Login (21–28)

**21. Walk me through login.**
Rate limits per IP and per IP+email hash → find the user → dummy hash if missing → verify the password → active/verified checks → find active memberships → tenant selection, MFA challenge, or issue tokens.

**22. Why a dummy password hash?**
So "unknown email" takes as long as "wrong password". Otherwise timing reveals which emails exist.

**23. Why can "Email address not verified" be specific?**
It's only returned after the password has been proven, so it doesn't help an attacker enumerate.

**24. What are the three login outcomes?**
`authenticated`, `mfa_required` (with a challenge token), and `tenant_selection_required` (with a list of organisations).

**25. How do rate limits on login work?**
Fixed windows in Redis: 100 per IP per 15 minutes, and 5 per IP+email per 15 minutes, reset on a successful login.

**26. Why not lock the account after N failures?**
Lockouts let attackers deny service to a victim. Per-IP+account limits slow guessing without letting a stranger lock you out from elsewhere.

**27. Where are failed logins recorded?**
In `login_attempts` (email, IP, reason) and, when the user exists, in `audit_logs` as `auth.login_failed`.

**28. How does a user switch organisation?**
`POST /auth/switch-tenant` checks for an active membership in the target and issues a new session (a new refresh family) whose `tid` is that tenant. The SPA clears its cache.

### JWT access tokens (29–37)

**29. What's in the access token?**
`sub`, `tid`, `role` (display only), `type`, `jti`, `iss`, `aud`, `iat`, `exp`. Valid for 15 minutes.

**30. Why 15 minutes?**
It limits a stolen token's window. Refresh makes it invisible to users.

**31. How do you prevent algorithm-confusion and `alg: none` attacks?**
`jwt.decode(..., algorithms=[configured_alg])` pins the algorithm. There's a unit test for `none`.

**32. Why validate `iss` and `aud`?**
So a token minted by another service that shares the secret can't be replayed here.

**33. What's the `type` claim for?**
To separate access tokens from MFA challenge tokens. A pre-MFA token can't call APIs.

**34. Do you authorise from the role claim?**
No. Permissions are re-read from the database on each request, so role changes and suspensions apply immediately.

**35. Isn't reading the DB on every request against the point of JWTs?**
It trades some statelessness for instant revocation of privileges, which is the right trade-off for an auth platform. The JWT still saves a session-table lookup and carries the tenant binding.

**36. How do you revoke an access token before it expires?**
A Redis denylist on `jti` (TTL = remaining lifetime), plus a per-user "revoked before" timestamp compared with `iat`.

**37. HS256 or RS256?**
HS256 here: a single service holds the key. If other services needed to *verify* tokens, I'd move to RS256 or EdDSA with a JWKS endpoint so they don't hold the signing key.

### Refresh tokens (38–48)

**38. Why are refresh tokens opaque rather than JWTs?**
They need server-side state for rotation and revocation anyway. An opaque random string with a stored hash is simpler and reveals nothing.

**39. Explain rotation.**
Each refresh consumes the presented token (sets `revoked_at` and `replaced_by_id`) and issues a new one in the same family.

**40. Explain reuse detection.**
Only the newest token in a family is valid. If an already-rotated token shows up again, someone has a copy, so we revoke the whole family and audit it.

**41. Who gets logged out on reuse?**
Both the attacker and the legitimate user. The user just signs in again; the attacker can't.

**42. Two requests refresh with the same token at the same time. What happens?**
`SELECT … FOR UPDATE` serialises them. One rotates; the other then sees a token rotated less than 5 seconds ago and gets a 401 without the family being revoked.

**43. Why the 5-second grace window?**
Multiple tabs and network retries legitimately resend the old token. Without the grace window, normal use would look like theft.

**44. Why commit before raising in the reuse branch?**
Raising would otherwise end the request without committing, and the family revocation would be lost.

**45. What does the frontend do to avoid refresh races?**
A single-flight promise: concurrent 401s share one `/auth/refresh` call, then each retries once.

**46. Where does the browser keep the refresh token?**
In an HttpOnly, SameSite=Strict cookie with `Path=/api/v1/auth` (and `Secure` in production). JavaScript can't read it, and it isn't sent to other paths.

**47. What happens to refresh when a member is removed or suspended?**
Refresh re-checks the user, membership and tenant. If any is inactive, it revokes the family and returns 401.

**48. Can a session last forever?**
Each rotation gets a fresh 7-day expiry, so an active session slides indefinitely. An absolute family lifetime isn't implemented; I'd add a `family_started_at` check.

### Sessions, logout, passwords (49–56)

**49. What does logout do?**
It revokes the refresh family, denylists the presented access token's `jti`, and clears the cookies.

**50. What does "sign out everywhere" do?**
It revokes all the user's refresh tokens and sets a Redis cutoff timestamp, so every access token issued earlier is rejected.

**51. How are sessions listed?**
Active refresh tokens (one per family) with device User-Agent, IP, tenant and expiry. The current one is identified by the cookie.

**52. Does revoking a single session kill its access token immediately?**
No: only the refresh family. The access token lasts up to 15 minutes. Logout-all covers that case.

**53. How is password reset protected?**
A generic 202, per-IP and per-email limits, a 15-minute single-use hashed token, only the newest link valid, a row lock, and every session revoked on success.

**54. Why does reset mark the email verified?**
Using the reset link proves control of the inbox, the same proof as verification.

**55. Why does changing the password keep me logged in?**
We revoke everything, then issue a fresh session for the caller. The strict `iat < cutoff` comparison lets the new token through.

**56. What's missing around passwords?**
A breached-password check (HIBP k-anonymity) and "your password was changed" notification emails.

### MFA (57–64)

**57. How does TOTP work?**
HMAC of a shared secret and the current 30-second time step, truncated to 6 digits (RFC 6238).

**58. How is the TOTP secret stored?**
Encrypted with Fernet. It can't be hashed, because the server needs the plaintext to compute codes.

**59. What is the MFA challenge token?**
A 5-minute JWT with `type=mfa_challenge`, returned after the password step. It's single-use (a Redis `SET NX` on its `jti`) and can't be used as an access token.

**60. How do you stop TOTP replay?**
After a successful verification, `SET mfa:used:{user}:{code} NX EX 120`. A second use fails.

**61. How do you stop TOTP brute force?**
5 attempts per 5 minutes per user, on login MFA and on the MFA management endpoints.

**62. What are recovery codes?**
8 random codes (64 bits each), shown once, stored as SHA-256, single-use with a row lock.

**63. What's needed to disable MFA?**
The password **and** a TOTP or recovery code.

**64. Is TOTP phishing-resistant?**
No. A real-time phishing proxy can relay codes. WebAuthn/passkeys would be; they're not implemented.

### RBAC (65–73)

**65. Describe the RBAC model.**
Global permission codes (17); per-tenant roles bundle them; a membership links a user to one role in one tenant.

**66. Why check permissions instead of role names?**
Tenants create custom roles. Code that checks `role == "Admin"` breaks and is easy to bypass by naming a role "Admin".

**67. What are the system roles?**
Admin (all permissions) and Member (four read permissions), created for every tenant and immutable.

**68. How do you prevent privilege escalation?**
`validate_grant`: you can only grant permissions you hold, and that applies to roles, API key scopes, invitations and role assignments.

**69. Why can't a user edit their own role?**
Otherwise they could add permissions to themselves indirectly.

**70. Why also check the permissions being removed from a role?**
Editing a more powerful role, even to strip it, lets a lower role interfere with a higher one.

**71. What is the last-Admin guard?**
Any change that would leave a tenant without an active Admin returns 409.

**72. How is `require_permission` implemented?**
A dependency factory: it returns a checker that depends on `get_auth_context`, computes the missing codes, audits `authz.denied`, and raises 403.

**73. Are there unused parts of the RBAC code?**
Yes: `require_role` is defined but unused, and `users:create/update/delete` (and in practice `users:read`) aren't required by any endpoint.

### Multi-tenancy and RLS (74–84)

**74. What's BOLA/IDOR?**
Broken object-level authorization: accessing another user's or tenant's object by changing an ID. It's OWASP API Security risk #1.

**75. How do you prevent it?**
Every lookup filters by ID **and** the caller's tenant (another tenant's ID → 404), plus RLS, plus UUIDs that can't be guessed.

**76. Why return 404 instead of 403 for another tenant's object?**
403 would confirm the object exists.

**77. What is Row-Level Security?**
A Postgres feature that adds a policy predicate to every query on a table, so rows outside the policy are invisible and can't be written.

**78. ENABLE vs FORCE RLS?**
ENABLE applies to normal roles but exempts the table owner. FORCE applies to the owner too. Superusers and `BYPASSRLS` roles always bypass it.

**79. How does the app make RLS apply if `DATABASE_URL` is a superuser?**
On connect it runs `SET ROLE saas_app`, a NOLOGIN, NOBYPASSRLS role. In production you should connect directly as a non-superuser.

**80. How is the tenant passed to Postgres?**
`set_config('app.current_tenant_id', <uuid>, true)`, transaction-local, applied by a SQLAlchemy `after_begin` hook on every transaction.

**81. Why transaction-local?**
Pooled connections are reused across requests. A session-level setting would leak tenant A's context to the next request.

**82. What happens with no tenant set?**
`NULLIF('', '')::uuid` is NULL, so the policy matches nothing: fail closed.

**83. Login has no tenant yet. How does it read memberships?**
An explicit `set_system_context` sets `app.rls_bypass = on` for that trusted flow only. Every bypass is a deliberate, reviewable call.

**84. How did you test RLS?**
Raw SQL as the app role: tables have FORCE on, the role can't bypass, you only see your tenant even with an explicit `WHERE`, no context → 0 rows, cross-tenant UPDATE affects 0 rows and INSERT errors, context doesn't leak across transactions, and the app connects as `saas_app`.

### API keys (85–89)

**85. What's the key format?**
`ak_live_<8 hex>.<secret>`. The prefix is stored for lookup; only the SHA-256 of the secret is stored.

**86. How are API key permissions determined?**
The key's scopes ∩ its creator's *current* role permissions.

**87. What happens to a key when its creator leaves?**
Authentication requires the creator to be an active member of an active tenant, so the key stops working.

**88. Can an API key create API keys?**
No. That endpoint also requires `get_user_context`, which rejects API-key principals.

**89. How are keys rate limited?**
600 requests per minute per key in Redis.

### Web security (90–97)

**90. How do you prevent CSRF?**
SameSite=Strict cookies plus a double-submit token: the readable `csrf_token` cookie must equal the `X-CSRF-Token` header (constant-time compare) on cookie-based refresh and logout.

**91. Why is the access token not in localStorage?**
Any XSS could read and exfiltrate it. In memory, it disappears with the page.

**92. Does HttpOnly fully protect against XSS?**
No. XSS can still make requests as the user while the page is open. It prevents theft of the long-lived token. CSP is the main XSS defence.

**93. What security headers does the API set?**
nosniff, `X-Frame-Options: DENY`, Referrer-Policy, Permissions-Policy, COOP, HSTS when cookies are secure, and on `/api/*` `Cache-Control: no-store` and `CSP default-src 'none'`.

**94. How is CORS configured?**
An explicit origin list with credentials; `*` is rejected in production at startup.

**95. What's mass assignment, and how do you stop it?**
Clients sending fields like `is_admin` or `tenant_id`. All request models use `extra="forbid"`, so unknown fields give 422.

**96. How do you prevent open redirects?**
`safeNext` only allows same-app paths: it must start with `/`, must not start with `//`, and must not contain backslashes.

**97. How do you prevent Host-header attacks?**
`TrustedHostMiddleware` with an explicit host list. Email links use the configured `FRONTEND_URL`, never the request host.

### FastAPI, database and Python (98–104)

**98. How do dependencies get cached?**
FastAPI resolves each dependency once per request, so `get_db` and `get_auth_context` are shared by everything that depends on them.

**99. Why `expire_on_commit=False`?**
So ORM objects remain usable after commit in async code without implicit lazy loads (which aren't allowed in async).

**100. Why does email sending use `asyncio.to_thread`?**
`smtplib` is blocking. Running it on the event loop would freeze every request.

**101. Is anything still blocking the event loop?**
Yes: Argon2 hashing runs synchronously. Under load I'd move it to a thread or process pool.

**102. How do domain errors become HTTP responses?**
Services raise `DomainError` subclasses with status codes; one exception handler converts them to `{"detail": ...}`. Unexpected errors become a generic 500 with a request ID.

**103. How are migrations managed?**
Six Alembic revisions; the URL comes from settings; RLS, roles and seed data are hand-written in migrations because autogenerate doesn't produce them.

**104. Why UUID primary keys?**
They can't be enumerated, which matters for multi-tenant APIs, and they can be generated without a DB round trip.

### Frontend (105–109)

**105. How does the SPA survive a page reload?**
On mount it calls `/auth/refresh` with the HttpOnly cookie, then `/users/me`.

**106. Why clear the query cache on login or tenant switch?**
So data from the previous identity or tenant is never shown.

**107. How is role-based UI done?**
Navigation filtered by `can()`, route guards, and `<Can>` wrappers, all from `me.permissions`. It's UX only.

**108. How does the axios interceptor avoid infinite loops?**
It only retries once per request (`_retried`), never for public auth endpoints, and never for the refresh call itself (`_skipAuthRetry`).

**109. How are 422 validation errors shown?**
`errorMessage()` picks the first field error and formats it as "Field: message".

### Testing and DevOps (110–115)

**110. Why not mock the database in tests?**
RLS, row locks and unique-constraint races only exist in a real Postgres.

**111. How do you protect developer data from tests?**
The test DB name must end in `_test` (otherwise the suite refuses to run), Redis DB 15 is used, and both are cleaned before tests.

**112. How do you test concurrency?**
`asyncio.gather` of parallel requests, e.g. 4 refreshes → exactly one 200, two verifications → one winner, and 20 interleaved cross-tenant requests → no leaks.

**113. What do the Playwright tests cover?**
Nine real journeys: register/verify/login, roles, invitations, API keys, MFA with real TOTP, sessions/audit/logout-all, password reset, mobile layout, and the landing/404 pages.

**114. How are the containers hardened?**
Non-root users, a slim base image, multi-stage frontend build, localhost-only ports, health checks, and secrets injected at runtime.

**115. How would you deploy migrations safely?**
Back up, run `alembic upgrade head` once as a release step, then roll out the app with readiness probes. Don't run migrations on every replica at startup.

### Scenario questions (116–125)

**116. A user reports being logged out randomly. How do you investigate?**
Search the audit log for `auth.refresh_token_reuse_detected` for that user. If it appears, check whether it's real theft (different IP or user agent) or a client race (multiple tabs, a retry storm, a mobile client without single-flight). Check clock skew and the grace window too.

**117. A refresh token was stolen from a device. What does the system do?**
The first collision between the attacker and the device triggers reuse detection, which kills the family. The user can also revoke the session, or sign out everywhere, which kills access tokens immediately via the Redis cutoff.

**118. A developer adds an endpoint and forgets the tenant filter.**
RLS still restricts rows to the token's tenant, because `get_auth_context` already set the context, so the bug becomes a non-event instead of a breach. Code review should still catch the missing `require_permission`.

**119. Someone gets a raw SQL injection in a tenant endpoint.**
The connection runs as `saas_app` under FORCE RLS with only the caller's tenant set, so they see only their own tenant's rows in the protected tables. Global tables like `users` aren't RLS-protected, which is why parameterised queries (the SQLAlchemy defaults used everywhere) remain essential.

**120. An admin wants a "Support" role that can view members but not change them.**
Create a custom role with `memberships:read` (and maybe `roles:read`). The UI then shows only the Members page, read-only.

**121. Your JWT secret leaked.**
Rotate it and restart: every access token and MFA challenge becomes invalid; refresh tokens are opaque DB rows, so clients just get new JWTs. Then review the audit logs. Long term: `kid`-based rotation.

**122. You must scale to 10× traffic.**
API processes are stateless, so add replicas behind a load balancer sharing Postgres and Redis. Watch the DB connection count (add a pooler), move Argon2 off the event loop, and consider caching permissions with explicit invalidation.

**123. A customer asks for SSO with their identity provider.**
Add OIDC: start/callback endpoints with PKCE, state and nonce, id_token validation via JWKS, and a `user_identities` table, then call the existing `issue_session`. The session model stays the same.

**124. A tenant is behind on payments and must be blocked now.**
`tenants.is_active = false` → their users get 403 on the next request and refresh fails. No token waiting needed.

**125. GDPR deletion request.**
Not implemented. I'd add a re-authenticated deletion flow: remove memberships (with last-Admin handling), anonymise audit references (FKs are `SET NULL`), revoke sessions, delete the MFA data and the user row (`CASCADE` covers tokens).

---
---

# PART 9: REFERENCE

---

## Chapter 33 — Glossary

The full alphabetical glossary (70+ terms, each linked to where it appears in this project) is in
**[GLOSSARY.md](GLOSSARY.md)**. The ten terms you must be able to define in an interview:

| Term | One-line definition |
|---|---|
| Access token | Short-lived (15 min) signed JWT sent as `Authorization: Bearer` |
| Refresh token | Long-lived (7 days) opaque secret used only to get new access tokens; rotated on each use |
| Token family | All refresh tokens descended from one login; revoked together on reuse |
| Reuse detection | Treating presentation of an already-rotated refresh token as theft |
| Tenant | An organisation; the unit of data isolation |
| Membership | A user's link to a tenant, with one role and a status |
| RBAC | Role-Based Access Control: users → roles → permissions |
| RLS | PostgreSQL Row-Level Security: per-row policies enforced by the database |
| BOLA / IDOR | Accessing another user's or tenant's object by changing an identifier |
| CSRF | A cross-site request that rides on the victim's cookies; stopped here by SameSite + double-submit |

---

## Chapter 34 — Common mistakes

A consolidated list of the mistakes this project avoids, and where. Use it as a review checklist for your own auth code.

### Passwords and accounts

| ❌ Mistake | ✅ What this project does | Where |
|---|---|---|
| Fast hashes (MD5/SHA) for passwords | Argon2id | `core/security.py` |
| "Email already exists" / "user not found" | Generic responses + dummy hash | `auth_service.register_user`, `login` |
| Client-only password rules | Pydantic `StrongPassword` | `schemas/auth.py` |
| Unbounded password length | `max_length=128` | same |
| Mixed-case duplicate emails | Lowercased + `CHECK` | `models/user.py` |

### Tokens and sessions

| ❌ Mistake | ✅ What this project does | Where |
|---|---|---|
| `jwt.decode` without `algorithms=` | Pinned algorithm + required claims + `type` | `decode_token` |
| Authorising from JWT claims | Permissions read from the DB per request | `get_auth_context` |
| Long-lived access tokens | 15 minutes | `config.py` |
| Tokens in localStorage | Access in memory, refresh in an HttpOnly cookie | `lib/api.ts`, `api/cookies.py` |
| Refresh without rotation or reuse detection | Rotation + family revocation | `refresh_session` |
| Refresh without a lock | `SELECT … FOR UPDATE` | same |
| Client-only logout | DB revocation + Redis denylist | `logout`, `token_store` |
| Raw tokens stored in the DB | SHA-256 only | every token model |
| Cookie auth without CSRF | SameSite=Strict + double-submit | `refresh_token_from` |
| Many tabs refreshing at once | Single-flight + grace window | `refreshAccessToken`, `REFRESH_REUSE_GRACE_SECONDS` |

### Authorization and tenancy

| ❌ Mistake | ✅ What this project does | Where |
|---|---|---|
| `if role == "admin"` | Permission codes | `require_permission` |
| Granting what you don't have | `validate_grant` | `rbac_service` |
| Removing the last admin | `_ensure_other_admin_exists` | `membership_service` |
| Tenant from a header or body | Tenant from the signed token only | `get_auth_context` |
| Missing tenant filter = breach | Filter + FORCE RLS | services + migration |
| Session-level `SET` on pooled connections | Transaction-local `set_config` | `db/session.py` |
| Testing RLS as a superuser | Tests `SET LOCAL ROLE saas_app` | `test_rls.py` |
| 403 for other tenants' objects | 404 | `get_tenant_role`, `_get_membership` |
| Accepting unknown JSON fields | `extra="forbid"` | `StrictModel` |

### Infrastructure

| ❌ Mistake | ✅ What this project does | Where |
|---|---|---|
| Logging secrets or links | The console backend omits links; audit details have no tokens | `email_service`, `audit_service` |
| Rate limiter fails open in production | Fails closed | `rate_limit.py` |
| Wildcard CORS with credentials | Explicit list; `*` rejected in production | `config.py` |
| Swagger exposed in production | Disabled | `main.py` |
| Root containers | `appuser`, nginx-unprivileged | Dockerfiles |
| Tests against the dev DB | `_test` suffix enforced | `conftest.py` |

### Mistakes this project still has (be ready to discuss)

- Argon2 runs on the event loop.
- `INCR` + `EXPIRE` are not atomic.
- `--forwarded-allow-ips "*"` in the Dockerfile.
- No absolute session lifetime; no JWT key rotation.
- Email via in-process `BackgroundTasks` (lost if the process dies, no retries).
- Dead code: `require_role`, the unused `department` column, and permissions with no endpoints.

---

## Chapter 35 — Cheat sheet

### Every endpoint (39 under `/api/v1` + 3 health routes + 2 hidden aliases)

Base path `/api/v1` (health endpoints sit at the root). **Auth** = what the caller needs.

| Method | Path | Auth | Rate limit | Notes |
|---|---|---|---|---|
| GET | `/health`, `/health/live` | — | — | liveness |
| GET | `/health/ready` | — | — | DB + Redis; 503 when not ready |
| POST | `/auth/register` | — | 20/h/IP | always 202 |
| POST | `/auth/verify-email` | — | 20/15m/IP | single-use token |
| POST | `/auth/resend-verification` | — | 20/15m/IP, 3/15m/email | always 202 |
| POST | `/auth/login` | — | 100/15m/IP, 5/15m/IP+email | 3 outcomes |
| POST | `/auth/login/mfa` | MFA challenge token | 5/5m/user | |
| POST | `/auth/switch-tenant` | user token | — | new session |
| POST | `/auth/refresh` | refresh (body, or cookie + CSRF) | 120/m/IP | rotation |
| POST | `/auth/logout` | refresh (body or cookie + CSRF) | — | + jti denylist if Bearer sent |
| POST | `/auth/logout-all` | user token | — | per-user cutoff |
| GET | `/auth/sessions` | user token | — | |
| DELETE | `/auth/sessions/{session_id}` | user token | — | session_id = family_id |
| POST | `/auth/forgot-password` | — | 20/15m/IP, 3/15m/email | always 202 |
| POST | `/auth/reset-password` | — | 20/15m/IP | revokes all sessions |
| POST | `/auth/change-password` | user session (no API key) | 5/5m/user | returns new tokens |
| GET | `/users/me` | user session | — | effective permissions |
| PATCH | `/users/me` | user session | — | name only |
| GET | `/mfa/status` | user token | — | |
| POST | `/mfa/setup` | user token | — | secret + QR |
| POST | `/mfa/verify-setup` | user token | 5/5m/user | returns 8 recovery codes |
| POST | `/mfa/disable` | user token | 5/5m/user | password + factor |
| POST | `/mfa/recovery-codes` | user token | 5/5m/user | password + TOTP |
| GET | `/permissions` | `roles:read` | — | catalogue |
| GET | `/roles` | `roles:read` | — | with member counts |
| POST | `/roles` | `roles:create` | — | grant ⊆ yours |
| PATCH | `/roles/{role_id}` | `roles:update` | — | not system roles, not your own |
| DELETE | `/roles/{role_id}` | `roles:delete` | — | not system roles, not in use |
| GET | `/memberships` | `memberships:read` | — | |
| PATCH | `/memberships/{membership_id}` | `memberships:update` | — | role and/or status |
| DELETE | `/memberships/{membership_id}` | `memberships:remove` | — | last-Admin guard |
| GET | `/invitations` | `memberships:invite` | — | pending only |
| POST | `/invitations` | `memberships:invite` | — | alias `POST /memberships/invite` (hidden) |
| DELETE | `/invitations/{invitation_id}` | `memberships:invite` | — | |
| POST | `/invitations/accept` | user token | — | alias `POST /memberships/accept-invite` (hidden) |
| GET | `/api-keys` | `api_keys:create` | — | no secrets |
| POST | `/api-keys` | `api_keys:create` + user session | — | key shown once |
| DELETE | `/api-keys/{key_id}` | `api_keys:revoke` | — | |
| GET | `/tenants/current` | `settings:read` | — | |
| PATCH | `/tenants/current` | `settings:update` | — | rename |
| GET | `/audit-logs` | `audit_logs:read` | — | `limit` ≤ 200, `offset`, `event_type` prefix |

"user token" = a valid access token for an active, verified user (`get_current_user`, no tenant
membership check). "user session" = a full tenant context from a JWT, with API keys rejected.
Endpoints marked with a permission accept either a JWT or an `X-API-Key`.

### Timings and limits

| Thing | Value |
|---|---|
| Access token | 15 min |
| Refresh token | 7 days (renewed on each rotation) |
| Refresh reuse grace | 5 s |
| MFA challenge | 5 min, single-use |
| Email verification link | 30 min |
| Password reset link | 15 min |
| Invitation | 7 days |
| API key default expiry | 90 days (1–365, or none) |
| Recovery codes | 8 × 64-bit |
| TOTP window | ±1 step (30 s) |

### Redis keys

`rl:{scope}:{id}` · `revoked:jti:{jti}` · `revoked:user:{user_id}` · `mfa:used:{user_id}:{code}` · `mfa:challenge:{jti}`

### Audit event types (as written in the code)

`auth.registered`, `auth.registration_duplicate`, `auth.email_verified`, `auth.login_failed`,
`auth.login_succeeded`, `auth.mfa_challenge_issued`, `auth.mfa_failed`, `auth.tenant_switched`,
`auth.refresh_token_reuse_detected`, `auth.logout`, `auth.logout_all`, `auth.session_revoked`,
`auth.password_changed`, `auth.password_reset_requested`, `auth.password_reset_completed`,
`authz.denied`, `mfa.enabled`, `mfa.disabled`, `mfa.recovery_codes_regenerated`,
`role.created`, `role.updated`, `role.deleted`, `membership.updated`, `membership.removed`,
`membership.invited`, `membership.invitation_revoked`, `membership.accepted`,
`api_key.created`, `api_key.revoked`, `tenant.updated`, `user.profile_updated`.

### Commands

```bash
# run (see the README for details)
docker compose up -d postgres redis mailpit
cd backend && alembic upgrade head && uvicorn app.main:app --reload --port 8000
cd frontend && npm run dev

# test
cd backend && pytest --cov=app
cd frontend && npx playwright test
```

### The 30-second answer to "how is it secure?"

> "Argon2id passwords, no enumeration, rate limits and TOTP MFA; 15-minute JWTs plus hashed, rotating
> refresh tokens with reuse detection in HttpOnly cookies with CSRF protection; instant revocation via
> Redis; permissions read from the database on every request with escalation guards; and tenant
> isolation enforced both in queries and by forced PostgreSQL Row-Level Security, all covered by tests
> that attack it."

---

*End of guide. Corrections: if the code changes, update the chapter and re-run the validation steps in [DOCS_PROGRESS.md](DOCS_PROGRESS.md).*
