# Sentinel — Secure Multi-Tenant Authentication & Authorization Platform

A production-style reference implementation of authentication, multi-tenant organizations, role-based
access control (RBAC), MFA, API keys and audit logging. The **FastAPI** backend enforces tenant isolation
at the application layer *and* in **PostgreSQL row-level security**. The **React** frontend uses
HttpOnly-cookie sessions with in-memory access tokens.

| | |
|---|---|
| Backend | Python 3.14 · FastAPI · SQLAlchemy 2 (async) · PostgreSQL 17 · Redis 7 · Alembic |
| Frontend | React 19 · TypeScript · Vite · TanStack Query · React Router 7 |
| Security | Argon2id · JWT (HS256, pinned) · rotating refresh tokens · TOTP MFA · RLS · CSRF double-submit |
| Tests | 61 pytest (real Postgres + Redis, 89% coverage) · 76-check live API smoke · 9 Playwright browser flows |

---

## Features

**Authentication**
- Registration creates an organization and makes the registrant its Admin. Email verification is required before sign-in.
- No account enumeration: register, resend-verification and forgot-password all respond identically for known and unknown emails. A duplicate registration emails the real owner instead.
- Argon2id password hashing, with a dummy-hash timing defense for unknown users. Password policy: 12+ characters and 3 of 4 character classes, or a 16+ character passphrase.
- Short-lived access JWTs (15 min) and opaque, hashed, rotating refresh tokens (7 days).
  - **Replay detection** revokes the whole token family.
  - A 5-second grace window absorbs concurrent-tab refreshes.
- Browser transport: the refresh token lives in an **HttpOnly, SameSite=Strict cookie scoped to `/api/v1/auth`**, and the access token is kept **in memory only**. Cookie-based refresh and logout require a CSRF double-submit header.
- Logout, logout-everywhere, a per-device session list and single-session revocation. Revoked access tokens are denylisted in Redis.
- Password reset by emailed single-use link. Completing a reset or changing your password revokes every session.
- TOTP MFA:
  - QR enrollment.
  - 8 hashed single-use recovery codes.
  - Encrypted secrets (Fernet).
  - Replay protection.
  - A single-use 5-minute MFA challenge token.
- Redis rate limiting per IP and per account (login, register, email actions, MFA, refresh, API keys).

**Multi-tenancy & RBAC**
- Users can belong to many organizations. Login shows an organization picker when there's more than one, and there is an in-app switcher.
- 17 permissions; system roles **Admin** (everything) and **Member** (read-only); custom roles.
- **Escalation guards**:
  - You can't grant permissions you don't hold.
  - You can't edit your own role or membership.
  - You can't manage someone whose role outranks yours.
  - System roles are immutable.
  - The last Admin can't be removed or demoted.
- Invitations by email: single-use, 7-day expiry, and only acceptable by the invited address.
- **PostgreSQL RLS** (`FORCE ROW LEVEL SECURITY`) on every tenant-scoped table. The API runs as a non-bypass role, so a missing `WHERE tenant_id = …` still can't leak data.
- API keys (`X-API-Key`) are hashed and scoped. A key's effective permissions are its scopes intersected with the creator's *current* role. Keys can't mint keys.
- An audit log of security events per organization, including authorization denials and token-reuse detection.

**Frontend**
- Pages:
  - Public: landing, register, verify email, resend verification, login (credentials → organization picker → MFA), forgot/reset password, accept invitation, 404.
  - App: overview, members and invitations, roles editor, API keys (shown once), audit log (filter and pagination), security (password, MFA, recovery codes, sessions), organization settings, unauthorized.
- Permission-aware navigation and actions; route guards; open-redirect-safe `?next=`.
- Single-flight token refresh shared by concurrent requests.
- Light and dark themes (follows the OS), responsive layout with a mobile sidebar, toasts, skeleton loaders, reduced-motion support.

---

## Project structure

```
.
├── backend/
│   ├── app/
│   │   ├── api/            # deps (auth context, permissions), cookies, health, v1 endpoints
│   │   ├── core/           # config, security (JWT/hashing), rate limiting, token store, crypto
│   │   ├── db/             # engine, RLS-aware session (SET ROLE + per-transaction tenant context)
│   │   ├── middleware/     # request id + security headers
│   │   ├── models/         # SQLAlchemy models
│   │   ├── schemas/        # Pydantic request/response models (extra="forbid")
│   │   └── services/       # business logic: auth, mfa, rbac, membership, api keys, audit, email
│   ├── alembic/            # migrations (incl. RLS policies)
│   ├── scripts/smoke_e2e.py  # live end-to-end API check against running servers + Mailpit
│   ├── tests/              # unit / integration / security (real Postgres + Redis)
│   └── Dockerfile
├── frontend/
│   ├── src/{auth,components,lib,pages,styles}
│   ├── e2e/                # Playwright browser tests
│   ├── nginx.conf          # SPA + same-origin /api proxy for the container image
│   └── Dockerfile
├── docs/                   # architecture, API, security, testing, final report
├── docker-compose.yml      # postgres, redis, mailpit (+ backend/frontend with --profile app)
└── .env.example
```

---

## Quick start (local development)

Prerequisites: Docker, Python 3.14, Node 22+.

```bash
cp .env.example .env            # then set JWT_SECRET_KEY and POSTGRES_PASSWORD (+ DATABASE_URL)
docker compose up -d postgres redis mailpit

# backend
python -m venv .venv && . .venv/Scripts/activate      # Windows; use .venv/bin/activate elsewhere
pip install -r backend/requirements.txt -r backend/requirements-dev.txt
cd backend && alembic upgrade head
uvicorn app.main:app --reload --port 8000

# frontend (new terminal)
cd frontend && npm install && npm run dev               # http://localhost:5173
```

- **Mailpit** at <http://localhost:8025> captures every email (verification, reset, invitations).
- API docs at <http://localhost:8000/docs> (disabled when `APP_ENV=production`).
- Vite proxies `/api` to the backend, so the browser sees a single origin.

### Everything in containers

```bash
docker compose --profile app up -d --build             # UI on http://localhost:8080
```

The backend container runs migrations on start (`RUN_MIGRATIONS=true`). nginx serves the SPA and proxies `/api`.

---

## Testing

```bash
# backend: unit + integration + security (uses a separate <db>_test database)
cd backend && pytest --cov=app

# static checks
ruff check app tests && bandit -c pyproject.toml -r app
cd ../frontend && npm run lint && npm run build

# live end-to-end (servers + Mailpit running)
python backend/scripts/smoke_e2e.py http://127.0.0.1:5173 http://127.0.0.1:8025
cd frontend && npx playwright test                      # drives your local Chrome
```

Latest results are in [docs/FINAL_REPORT.md](docs/FINAL_REPORT.md).

---

## Configuration

All settings come from environment variables (see [.env.example](.env.example)). Important ones:

| Variable | Purpose |
|---|---|
| `JWT_SECRET_KEY` | HMAC key for access tokens (32+ chars required in production) |
| `MFA_ENCRYPTION_KEY` | Fernet key for TOTP secrets (required in production) |
| `DB_APP_ROLE` | Non-login PostgreSQL role the API switches to so RLS applies (`saas_app`) |
| `COOKIE_SECURE` | Must be `true` in production (HTTPS) |
| `EMAIL_BACKEND` | `smtp` (Mailpit/real SMTP), `console`, or `memory` (tests) |
| `FRONTEND_URL` | Base URL for links in emails |
| `CORS_ORIGINS`, `TRUSTED_HOSTS` | Allowed browser origins / Host headers |

The app refuses to start in production with a weak JWT secret, no MFA key, or insecure cookies.

---

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [API reference](docs/API.md)
- [Security model](docs/SECURITY.md)
- [Testing guide](docs/TESTING.md)
- [Final implementation report](docs/FINAL_REPORT.md)

## Known limitations

- Social/OIDC login (e.g. Google) is **not implemented**.
- Email change and account deletion flows are not implemented.
- Rate limiting is per Redis instance. It fails open outside production and closed in production.
