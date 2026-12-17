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

## How to run it

There are two ways to run the project:

| Option | When to use it | URL |
|---|---|---|
| **A. Local development** (infra in Docker, backend and frontend on your machine) | Day-to-day coding, hot reload, running tests | <http://localhost:5173> |
| **B. Everything in Docker** | Quick demo, production-like setup | <http://localhost:8080> |

### Prerequisites

| Tool | Version | Check with |
|---|---|---|
| Docker Desktop (with Compose) | recent | `docker compose version` |
| Python | 3.12+ (developed on 3.14) | `python --version` |
| Node.js + npm | 22+ (the Docker image uses Node 24) | `node --version` |
| Google Chrome | any recent | only needed for the Playwright E2E tests |

### Step 1: Create your `.env` (both options)

The backend reads `.env` from the **repository root** (and from `backend/.env` if present).

```bash
cp .env.example .env          # Windows PowerShell: Copy-Item .env.example .env
```

Then edit `.env`:

1. Choose a database password and put the **same** value in `POSTGRES_PASSWORD` and inside `DATABASE_URL`.
2. Generate a JWT secret and paste it into `JWT_SECRET_KEY`:
   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(64))"
   ```
3. Optional in development, **required** in production: generate a Fernet key for `MFA_ENCRYPTION_KEY`
   (run this after installing the backend requirements in Step 3):
   ```bash
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

Never commit `.env`. It is already in `.gitignore`.

---

### Option A: Local development

#### Step 2: Start PostgreSQL, Redis and Mailpit

From the repository root:

```bash
docker compose up -d postgres redis mailpit
docker compose ps                 # wait until postgres and redis show "healthy"
```

| Service | Address on your machine |
|---|---|
| PostgreSQL | `localhost:5433` (note: **5433**, not 5432) |
| Redis | `localhost:6379` |
| Mailpit SMTP / web UI | `localhost:1025` / <http://localhost:8025> |

#### Step 3: Run the backend (FastAPI)

Create the virtual environment **in the repository root** and install the dependencies:

```powershell
# Windows (PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend/requirements-dev.txt
```

```bash
# macOS / Linux (or Git Bash on Windows: source .venv/Scripts/activate)
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements-dev.txt
```

`requirements-dev.txt` includes `requirements.txt` plus pytest, httpx, ruff and bandit. For
runtime only, `pip install -r backend/requirements.txt` is enough.

Apply the database migrations and start the API. **Run both commands from `backend/`**, because
the app is imported as `app.main`:

```bash
cd backend
alembic upgrade head                          # creates tables, permission seed and RLS policies
uvicorn app.main:app --reload --port 8000
```

Check that it's up:

| URL | Expected |
|---|---|
| <http://localhost:8000/health/ready> | `{"status":"ready","checks":{"database":true,"redis":true}}` (HTTP 503 with `"not_ready"` if either is down) |
| <http://localhost:8000/docs> | Swagger UI (disabled when `APP_ENV=production`) |

#### Step 4: Run the frontend (React + Vite)

In a **second terminal**:

```bash
cd frontend
npm install                 # first time only (or `npm ci` for an exact lockfile install)
npm run dev                 # http://localhost:5173
```

Vite proxies `/api` and `/health` to `http://localhost:8000`, so the browser sees one origin and
the HttpOnly refresh cookie works without any CORS setup. To point it at a different backend, set
`VITE_API_PROXY_TARGET` before `npm run dev`.

#### Step 5: Try it

1. Open <http://localhost:5173> and click **Create account**.
2. Open Mailpit at <http://localhost:8025> and click the verification link in the email.
3. Sign in. You are the Admin of your new organisation.
4. Invite a second email from **Members**; the invitation email also arrives in Mailpit.

#### Stopping

- Backend and frontend: `Ctrl+C` in their terminals.
- Infrastructure: `docker compose stop` (keeps data) or `docker compose down` (removes the containers but keeps the volumes).
- `docker compose down -v` **deletes the database and Redis data**. Use it only if you want a clean slate.

---

### Option B: Everything in Docker

After Step 1:

```bash
docker compose --profile app up -d --build
```

- UI: <http://localhost:8080>. Nginx serves the built SPA and proxies `/api` to the backend.
- API: <http://localhost:8000> · Mailpit: <http://localhost:8025>
- The backend container runs `alembic upgrade head` on start (`RUN_MIGRATIONS=true`) and runs as a non-root user.
- Compose overrides `DATABASE_URL`, `REDIS_URL`, `SMTP_HOST`, `FRONTEND_URL` and `CORS_ORIGINS`
  to use the container network, so your `.env` values for those don't matter here.
- Logs: `docker compose logs -f backend` · Stop: `docker compose --profile app down`

---

### Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `ModuleNotFoundError: No module named 'app'` | You ran `uvicorn` or `alembic` outside `backend/`. Run `cd backend` first |
| `connection refused` on port 5433 | Postgres isn't running or isn't healthy yet: `docker compose ps` |
| `password authentication failed` | `POSTGRES_PASSWORD` and the password in `DATABASE_URL` differ. If you changed it after the first start, the old volume still has the old password: `docker compose down -v` (deletes data) and start again |
| `/health/ready` shows `"redis": false` | Redis isn't running. In development the API still works but rate limits and token revocation are skipped |
| No email arrives | Check `EMAIL_BACKEND=smtp`, `SMTP_HOST=localhost`, `SMTP_PORT=1025`, and look in Mailpit at <http://localhost:8025> |
| Port 5173 already in use | Vite uses `strictPort`. Stop the other process using that port |
| `Activate.ps1 cannot be loaded` (PowerShell) | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or use Git Bash |
| Signed out after every page reload | Open the app on the same host the backend expects (`localhost:5173`), not a different hostname, so the cookie is sent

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

### Read it online

**[Open the documentation site](https://claude.ai/artifact/ChiV3dpZKqxayiU39y7nge)**: every document below in one
browsable page, with an architecture overview, a suggested reading order, full-text search across all docs, and
an "On this page" sidebar. It has the same content as the Markdown files in `docs/`.

> The site shows the docs as they were when it was created. If a Markdown file is newer, the file is the
> source of truth.

### Read it in the repository

Start here:
- **[Complete project learning guide](docs/COMPLETE_PROJECT_LEARNING_GUIDE.md)**: 35 chapters, from beginner to interview-ready

Deep dives:
- [Architecture deep dive](docs/ARCHITECTURE_DEEP_DIVE.md)
- [Database schema explained](docs/DATABASE_SCHEMA_EXPLAINED.md)
- [Authentication flows](docs/AUTHENTICATION_FLOW.md)
- [Authorization and RBAC](docs/AUTHORIZATION_AND_RBAC.md)
- [Multi-tenant security](docs/MULTI_TENANT_SECURITY.md)
- [Frontend architecture](docs/FRONTEND_ARCHITECTURE.md)
- [Testing and deployment](docs/TESTING_AND_DEPLOYMENT.md)

Practise:
- [Interview preparation](docs/INTERVIEW_PREPARATION.md)
- [Glossary](docs/GLOSSARY.md)

Reference:
- [Architecture summary](docs/ARCHITECTURE.md)
- [API reference](docs/API.md)
- [Security model](docs/SECURITY.md)
- [Testing guide](docs/TESTING.md)
- [Final implementation report](docs/FINAL_REPORT.md)

## Known limitations

- Social/OIDC login (e.g. Google) is **not implemented**.
- Email change and account deletion flows are not implemented.
- Rate limiting is per Redis instance. It fails open outside production and closed in production.
