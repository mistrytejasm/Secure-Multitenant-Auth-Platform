# Secure Multi-Tenant Auth Platform

A production-oriented **multi-tenant authentication and authorization backend** built with **FastAPI**, **PostgreSQL**, **SQLAlchemy 2 (async)** and **Redis**.

It covers the full identity lifecycle for a SaaS product: tenant-aware registration, email verification, login with short-lived JWT access tokens, rotating refresh tokens with replay detection, TOTP multi-factor authentication, tenant-scoped role-based access control (RBAC), member invitations, API keys, and audit logging.

---

## Table of Contents

- [Features](#features)
- [Tech Stack](#tech-stack)
- [Architecture](#architecture)
- [Project Structure](#project-structure)
- [Data Model](#data-model)
- [Authentication Flows](#authentication-flows)
- [Authorization (RBAC) Model](#authorization-rbac-model)
- [API Reference](#api-reference)
- [Getting Started](#getting-started)
- [Configuration](#configuration)
- [Database Migrations](#database-migrations)
- [Running Tests](#running-tests)
- [Security Design](#security-design)
- [Project Status & Roadmap](#project-status--roadmap)
- [Further Documentation](#further-documentation)

---

## Features

### Authentication
- **Tenant-aware registration**: one atomic transaction creates the tenant (organization), the user, a system `Admin` role, the membership, and an email verification token.
- **Email verification** with single-use, hashed, time-limited (30 min) tokens.
- **Login scoped to a tenant** (`email` + `password` + `tenant_slug`), allowed only for active, verified users with an active membership in an active tenant.
- **Argon2id password hashing** via `pwdlib`, with a minimum password length of 12.
- **JWT access tokens** (HS256, 15 min by default) with strict validation of `iss`, `aud`, `exp`, `type` and `jti`.
- **Opaque refresh tokens** (7 days by default), stored only as SHA-256 hashes and **rotated on every use**.
- **Refresh token replay detection**: reusing a rotated token revokes the whole token family.
- **Logout** revokes the entire refresh token family; **logout-all** revokes every session of the user.
- **Password reset** (single-use hashed token, 15 min TTL, enumeration-safe response) and **password change**; both revoke all existing refresh tokens.
- **Access token denylist** support: `revoked:{jti}` keys in Redis are checked on every authenticated request.

### Multi-Factor Authentication (TOTP)
- TOTP enrollment compatible with Google Authenticator, Authy, 1Password and similar apps (provisioning URI for a QR code).
- TOTP secrets **encrypted at rest** with Fernet (AES-128-CBC + HMAC).
- 8 single-use **recovery codes**, stored hashed and shown once.
- Disabling MFA requires the account password **and** a valid TOTP code.
- Redis rate limiting on MFA verification (5 attempts / 5 minutes).

### Multi-Tenancy and Authorization
- **Shared database with tenant isolation**: every tenant-scoped row carries a `tenant_id`, and the tenant is always taken from the validated JWT, never from client input.
- **Composite foreign keys** (`role_id, tenant_id`) so a membership cannot point at another tenant's role.
- **Tenant-scoped roles** with a global **permission catalog** (`users:*`, `roles:*`, `memberships:*`, `settings:*`, `audit_logs:read`, `api_keys:*`).
- `require_permission("<code>")` FastAPI dependency for declarative, per-endpoint permission checks.
- Transaction-local PostgreSQL setting `app.current_tenant_id`, ready for Row-Level Security policies.
- **Invitations**: invite by email with a role; tokens are hashed, expire after 7 days, and can only be accepted by the invited email address.
- Membership management: change role, suspend or reactivate, remove (you cannot remove your own membership).

### API Keys
- Format: `ak_live_<prefix>.<secret>`. The full key is shown **once**; only the prefix and a SHA-256 hash of the secret are stored.
- Optional scopes and expiry (1–365 days, 90 by default), plus revocation.

### Observability and Hardening
- **Audit log** for sensitive events (`mfa.enabled`, `role.created`, `membership.invited`, `api_key.revoked`, and others).
- **Request ID** middleware: accepts or generates `X-Request-ID`, echoes it in the response, and adds it to every log line.
- **Security headers**: `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`.
- Strict **CORS allowlist** from configuration.
- **Liveness and readiness probes** with real PostgreSQL and Redis checks.

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| Language | Python 3.12+ (developed on 3.14) |
| Web framework | FastAPI + Uvicorn |
| ORM | SQLAlchemy 2.x (async) with `asyncpg` |
| Migrations | Alembic |
| Database | PostgreSQL 17 |
| Cache / rate limiting / token denylist | Redis 7.4 |
| Validation and settings | Pydantic v2, `pydantic-settings`, `email-validator` |
| Password hashing | Argon2id (`pwdlib[argon2]`) |
| Tokens | PyJWT (HS256) |
| MFA | `pyotp` (TOTP) + `cryptography` (Fernet) |
| Testing | `pytest`, `pytest-asyncio`, `httpx` |
| Frontend | React 19 + TypeScript + Vite, React Router, TanStack Query, Axios |
| Infrastructure | Docker Compose |

---

## Architecture

```
                ┌──────────────────────────────────────────────────────────┐
 Client ──────► │  FastAPI app (app/main.py)                               │
 (SPA / API)    │                                                          │
                │  Middleware: RequestContext (X-Request-ID, sec headers)  │
                │              CORS allowlist                              │
                │                                                          │
                │  Routers  /health/*      liveness & readiness            │
                │           /api/v1/auth   register, verify, login, ...    │
                │           /api/v1/users  current identity                │
                │           /api/v1/mfa    TOTP setup / disable            │
                │           /api/v1/...    roles, memberships, audit logs  │
                │           /api/v1/api-keys                               │
                │                                                          │
                │  Dependencies (app/core/dependencies.py)                 │
                │    get_current_token_payload → get_current_user          │
                │      → get_current_membership → require_permission(...)  │
                │                                                          │
                │  Services (app/services/*)  business logic               │
                │  Models   (app/models/*)    SQLAlchemy ORM               │
                └───────────────┬──────────────────────────┬───────────────┘
                                │                          │
                        ┌───────▼────────┐         ┌───────▼────────┐
                        │ PostgreSQL 17  │         │   Redis 7.4    │
                        │ users, tenants │         │ rate limits    │
                        │ roles, tokens  │         │ jti denylist   │
                        │ audit logs ... │         │                │
                        └────────────────┘         └────────────────┘
```

**How a request is handled**

1. `RequestContextMiddleware` assigns a request ID and adds security headers.
2. `HTTPBearer` extracts the access token, and `decode_access_token` checks the signature and the `iss`, `aud`, `exp`, `iat`, `jti`, `sub`, `tid`, `role` and `type` claims.
3. The token's `jti` is looked up in the Redis denylist.
4. `get_current_user` loads the user and requires them to be active and verified.
5. `get_current_membership` sets `app.current_tenant_id` for the transaction and requires an active membership in an active tenant.
6. `require_permission(code)` checks the role's permissions. Roles named `Owner` and `Admin` are allowed through.
7. The endpoint runs, writes an audit event where relevant, and commits.

---

## Project Structure

```
.
├── alembic/                       # Alembic environment and migration versions
│   └── versions/
│       ├── 03cd45c43c62_create_core_identity_tables.py
│       ├── d37814501f67_add_email_verification_tokens.py
│       ├── 4224ef76bd88_add_refresh_tokens.py
│       └── 75ffdcdd6f3e_add_security_mfa_api_keys_audit_logs_.py
├── app/
│   ├── main.py                    # App factory, lifespan (Redis/DB), middleware, routers
│   ├── api/
│   │   ├── routes/health.py       # /health/live, /health/ready
│   │   └── v1/
│   │       ├── router.py          # Aggregates all v1 routers under /api/v1
│   │       └── endpoints/
│   │           ├── auth.py        # register, verify-email, login, refresh, logout
│   │           ├── users.py       # /users/me
│   │           ├── mfa.py         # TOTP setup / verify / disable
│   │           ├── rbac.py        # permissions, roles, memberships, invitations, audit logs
│   │           └── api_keys.py    # API key lifecycle
│   ├── core/
│   │   ├── config.py              # Settings (pydantic-settings, .env)
│   │   ├── database.py            # Async engine, session factory, get_db
│   │   ├── security.py            # Argon2id, JWT encode/decode, token hashing
│   │   ├── dependencies.py        # Auth, tenant and permission dependencies
│   │   ├── crypto.py              # Fernet encryption for MFA secrets
│   │   ├── rate_limit.py          # Redis fixed-window rate limiter
│   │   ├── redis.py               # Redis client factory
│   │   └── logging.py             # Structured logging with request ID
│   ├── db/session.py              # Re-exports engine/session from core.database
│   ├── middleware/
│   │   └── request_context.py     # X-Request-ID + security headers
│   ├── models/                    # SQLAlchemy models (see Data Model)
│   ├── schemas/auth.py            # Pydantic request/response schemas
│   └── services/
│       ├── auth_service.py        # Registration, verification, login, refresh, logout
│       ├── rbac_service.py        # Permission catalog seeding and assignment
│       ├── audit_service.py       # Audit event recording
│       └── email_service.py       # Email delivery hook (stub)
├── docker/nginx/                  # Reverse proxy config (placeholder)
├── docs/                          # Implementation plan, project and security audits
├── frontend/                      # React + TypeScript + Vite client (login, register, dashboard)
├── tests/                         # pytest test suite (incl. tests/security/)
├── docker-compose.yml             # PostgreSQL + Redis
├── alembic.ini
├── requirements.txt
├── .env.example
└── AUTH_IMPLEMENTATION_PLAN.md    # Full design notes and learning plan
```

---

## Data Model

All tables use UUID primary keys and timezone-aware `created_at` / `updated_at` timestamps.

| Table | Purpose | Key columns / constraints |
| :--- | :--- | :--- |
| `tenants` | Organizations | `name`, unique `slug`, `is_active` |
| `users` | Global user identities | unique lowercase `email` (check constraint), `password_hash`, `is_email_verified`, `is_active`, `mfa_enabled` |
| `roles` | Tenant-scoped roles | `tenant_id`, `name`, `is_system`; unique (`tenant_id`, `name`) |
| `permissions` | Global permission catalog | unique `code` (for example `roles:create`) |
| `role_permissions` | Role ↔ permission link | composite PK (`role_id`, `permission_id`) |
| `tenant_memberships` | User ↔ tenant ↔ role | unique (`tenant_id`, `user_id`); composite FK (`role_id`, `tenant_id`) → `roles`; `status` (`active` / `suspended`) |
| `email_verification_tokens` | Email verification | SHA-256 `token_hash`, `expires_at`, `used_at` |
| `password_reset_tokens` | Password reset | SHA-256 `token_hash`, `expires_at`, `used_at` |
| `refresh_tokens` | Refresh sessions | `token_hash`, `family_id`, `expires_at`, `revoked_at`, `replaced_by_id` |
| `mfa_methods` | TOTP enrollment | one per user, Fernet-encrypted `encrypted_secret`, `is_verified` |
| `mfa_recovery_codes` | Backup codes | hashed `code_hash`, `used_at` |
| `api_keys` | Tenant API keys | unique `key_prefix`, `secret_hash`, `scopes` (JSON), `is_active`, `expires_at`, `last_used_at` |
| `invitations` | Pending tenant invites | `email`, `role_id`, `token_hash`, `status`, `expires_at`, `accepted_at` |
| `audit_logs` | Security event trail | `tenant_id`, `user_id`, `event_type`, `ip_address`, `user_agent`, `details` (JSON) |
| `login_attempts` | Login telemetry | `email`, `ip_address`, `succeeded`, `failure_reason` |

```
tenants 1───* roles 1───* role_permissions *───1 permissions
   │            │
   │            └──────────┐
   1                       1
   │                       │
   *                       *
tenant_memberships *───1 users 1───* refresh_tokens
                              ├──* email_verification_tokens
                              ├──* password_reset_tokens
                              ├──1 mfa_methods
                              └──* mfa_recovery_codes
tenants 1───* api_keys | invitations | audit_logs
```

---

## Authentication Flows

### 1. Registration → Email Verification

```
POST /api/v1/auth/register  { name, email, password, company_name }
  └─ in one transaction:
       • reject duplicate email (409)
       • hash password (Argon2id)
       • create Tenant (slug = slugified company name + random suffix)
       • create User (unverified)
       • create system "Admin" role for the tenant
       • create active TenantMembership (user → Admin)
       • create EmailVerificationToken (SHA-256 hash stored, 30 min TTL)
  └─ background task: send verification email with the raw token
  ← 202 Accepted

POST /api/v1/auth/verify-email  { token }
  └─ lock token row (SELECT ... FOR UPDATE), check unused and unexpired
  └─ mark user verified, mark token used
  ← 200 "Email verified successfully."
```

### 2. Login

```
POST /api/v1/auth/login  { email, password, tenant_slug }
  └─ join User ⋈ TenantMembership ⋈ Tenant ⋈ Role
  └─ require: active user, active tenant, active membership, verified email
  └─ verify Argon2id hash
  └─ issue access JWT { sub, tid, role, type="access", jti, iss, aud, iat, exp }
  └─ issue opaque refresh token (new family_id), store its SHA-256 hash
  ← 200 { access_token, refresh_token, token_type: "bearer", expires_in }
```

Every failure returns the same generic `401 Invalid email, password, or account.`, so the response does not reveal which accounts exist.

### 3. Refresh Token Rotation and Replay Detection

```
POST /api/v1/auth/refresh  { refresh_token }
  └─ lock the token row
  ├─ already revoked?   → REPLAY: revoke every live token in the family → 401
  ├─ expired?           → revoke → 401
  ├─ user/tenant/membership no longer active? → revoke → 401
  └─ otherwise:
       • create a new refresh token in the same family
       • revoke the old one and set replaced_by_id
       • issue a new access token
  ← 200 { access_token, refresh_token, ... }
```

If an attacker steals a refresh token and either party uses it after rotation, the whole session family is invalidated.

### 4. Logout

```
POST /api/v1/auth/logout  { refresh_token }
  └─ revoke every active refresh token in the family
  ← 200 "Logged out successfully."
```

### 5. TOTP MFA Enrollment

```
POST /api/v1/mfa/setup          (Bearer)  ← { secret, provisioning_uri }
POST /api/v1/mfa/verify-setup   (Bearer)  { code }
     └─ rate limited, verifies TOTP (±1 step), enables MFA
     ← { message, recovery_codes[8] }   (shown once)
POST /api/v1/mfa/disable        (Bearer)  { password, code }
```

---

## Authorization (RBAC) Model

- Permissions are **global codes**, and roles are **per tenant**.
- Each user has **one role per tenant**, through `tenant_memberships`.
- On registration the creator gets the system `Admin` role in their new tenant.
- The permission catalog is seeded on demand (`ensure_permissions_seeded`).

| Permission | Description |
| :--- | :--- |
| `users:read` / `users:create` / `users:update` / `users:delete` | Manage users in the tenant |
| `roles:read` / `roles:create` / `roles:update` / `roles:delete` | Manage roles and their permissions |
| `memberships:read` / `memberships:invite` / `memberships:update` / `memberships:remove` | Manage tenant members |
| `settings:read` / `settings:update` | Tenant settings |
| `audit_logs:read` | View the tenant audit log |
| `api_keys:create` / `api_keys:revoke` | Manage API keys |

Using it in an endpoint:

```python
@router.post("/roles")
async def create_role(
    payload: CreateRoleRequest,
    ctx = Depends(require_permission("roles:create")),
    db: AsyncSession = Depends(get_db),
):
    user, tenant, membership, role = ctx
    ...
```

Every query in tenant-scoped endpoints filters by `tenant.id` from the token. Requests for another tenant's objects return `404`, which prevents BOLA (Broken Object Level Authorization) and does not confirm that the object exists.

---

## API Reference

Interactive docs are available once the server is running:

- Swagger UI: `http://localhost:8000/docs`
- ReDoc: `http://localhost:8000/redoc`
- OpenAPI JSON: `http://localhost:8000/openapi.json`

### Health

| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| GET | `/health` | – | Basic status |
| GET | `/health/live` | – | Liveness probe |
| GET | `/health/ready` | – | Readiness probe: checks PostgreSQL and Redis (returns `503` if either is down) |

### Authentication: `/api/v1/auth`

| Method | Path | Body | Success | Errors |
| :--- | :--- | :--- | :--- | :--- |
| POST | `/register` | `name`, `email`, `password` (12–128 chars), `company_name` | `202` | `409`, `422` |
| POST | `/verify-email` | `token` | `200` | `400` |
| POST | `/login` | `email`, `password`, `tenant_slug` | `200` token pair | `401` |
| POST | `/refresh` | `refresh_token` | `200` new token pair | `401` |
| POST | `/logout` | `refresh_token` | `200` | – |
| POST | `/logout-all` | Bearer | `200` | `401` |
| POST | `/forgot-password` | `email` | `200` (always) | – |
| POST | `/reset-password` | `token`, `new_password` | `200` | `400` |
| POST | `/change-password` | Bearer + `current_password`, `new_password` | `200` | `400`, `401` |

### Users: `/api/v1/users`

| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| GET | `/me` | Bearer | Returns `user_id`, `tenant_id` and `role` from the access token |

### MFA: `/api/v1/mfa`

| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| POST | `/setup` | Bearer | Generate a TOTP secret and provisioning URI |
| POST | `/verify-setup` | Bearer | Confirm a TOTP code, enable MFA, return recovery codes |
| POST | `/disable` | Bearer | Disable MFA (requires password and TOTP code) |

### RBAC and Tenant Management: `/api/v1`

| Method | Path | Required permission | Description |
| :--- | :--- | :--- | :--- |
| GET | `/permissions` | `roles:read` | List the permission catalog |
| GET | `/roles` | `roles:read` | List tenant roles with their permissions |
| POST | `/roles` | `roles:create` | Create a custom role |
| PATCH | `/roles/{role_id}` | `roles:update` | Update a role (system role names cannot change) |
| DELETE | `/roles/{role_id}` | `roles:delete` | Delete a custom role (system roles are protected) |
| GET | `/memberships` | `memberships:read` | List tenant members |
| POST | `/memberships/invite` | `memberships:invite` | Invite a user by email with a role |
| POST | `/memberships/accept-invite` | Bearer | Accept an invitation (email must match) |
| PATCH | `/memberships/{membership_id}` | `memberships:update` | Change role or status (`active` / `suspended`) |
| DELETE | `/memberships/{membership_id}` | `memberships:remove` | Remove a member |
| GET | `/audit-logs` | `audit_logs:read` | Latest 100 audit events for the tenant |

### API Keys: `/api/v1/api-keys`

| Method | Path | Required permission | Description |
| :--- | :--- | :--- | :--- |
| GET | `/api-keys` | `api_keys:create` | List the tenant's keys (metadata only) |
| POST | `/api-keys` | `api_keys:create` | Create a key; the full key is returned **once** |
| DELETE | `/api-keys/{key_id}` | `api_keys:revoke` | Revoke a key |

### Example Session (curl)

```bash
# 1. Register
curl -X POST http://localhost:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"name":"Jane Doe","email":"jane@acme.io","password":"a-very-strong-password","company_name":"Acme Inc"}'

# 2. Verify the email (token from the verification email)
curl -X POST http://localhost:8000/api/v1/auth/verify-email \
  -H "Content-Type: application/json" \
  -d '{"token":"<verification-token>"}'

# 3. Log in (tenant_slug looks like "acme-inc-1a2b3c4d")
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"jane@acme.io","password":"a-very-strong-password","tenant_slug":"acme-inc-1a2b3c4d"}'

# 4. Call a protected endpoint
curl http://localhost:8000/api/v1/users/me \
  -H "Authorization: Bearer <access_token>"

# 5. Rotate tokens
curl -X POST http://localhost:8000/api/v1/auth/refresh \
  -H "Content-Type: application/json" \
  -d '{"refresh_token":"<refresh_token>"}'
```

---

## Getting Started

### Prerequisites

- Python **3.12+**
- Docker and Docker Compose
- Git

### 1. Clone the repository

```bash
git clone https://github.com/mistrytejasm/Secure-Multitenant-Auth-Platform.git
cd Secure-Multitenant-Auth-Platform
```

### 2. Create a virtual environment and install dependencies

```bash
python -m venv .venv

# Windows (PowerShell)
.venv\Scripts\Activate.ps1
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
pip install pyjwt redis pyotp   # also imported by the app (see note below)
```

> **Note:** `requirements.txt` does not yet list `pyjwt`, `redis` and `pyotp`, although the application imports them. Install them as shown above until they are added.

### 3. Configure environment variables

```bash
cp .env.example .env
```

Edit `.env` and set at least `POSTGRES_PASSWORD`, `DATABASE_URL` and `JWT_SECRET_KEY` (see [Configuration](#configuration)). Generate strong secrets:

```bash
# JWT secret
python -c "import secrets; print(secrets.token_urlsafe(64))"

# Fernet key for MFA secret encryption
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

> Docker Compose publishes PostgreSQL on host port **5433**, so point `DATABASE_URL` at `localhost:5433` when using the bundled container:
> `postgresql+asyncpg://saas_user:<password>@localhost:5433/saas_auth`

### 4. Start PostgreSQL and Redis

```bash
docker compose up -d
docker compose ps   # wait until both services are "healthy"
```

### 5. Apply database migrations

```bash
alembic upgrade head
```

### 6. Run the API

```bash
uvicorn app.main:app --reload
```

Open `http://localhost:8000/docs` for the Swagger UI and check `http://localhost:8000/health/ready`.

### 7. Run the frontend (optional)

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
```

The client calls `VITE_API_URL` (default `http://localhost:8000/api/v1`).

---

## Configuration

All settings are loaded from environment variables or `.env` by `app/core/config.py`.

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `APP_NAME` | | `SaaS Authentication Platform` | Application title in OpenAPI |
| `APP_ENV` | | `development` | Environment name |
| `DEBUG` | | `false` | Debug mode and SQL echo |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | ✔ (Docker) | – | Used by `docker-compose.yml` |
| `DATABASE_URL` | ✔ | – | `postgresql+asyncpg://user:pass@host:port/db` |
| `REDIS_URL` | ✔ | – | `redis://localhost:6379/0` |
| `JWT_SECRET_KEY` | ✔ | – | HMAC secret for access tokens (use 64+ random bytes) |
| `JWT_ALGORITHM` | | `HS256` | JWT signing algorithm |
| `JWT_ISSUER` | | `saas-auth-api` | `iss` claim |
| `JWT_AUDIENCE` | | `saas-api` | `aud` claim |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | | `15` | Access token lifetime |
| `REFRESH_TOKEN_EXPIRE_DAYS` | | `7` | Refresh token lifetime |
| `MFA_ENCRYPTION_KEY` | Recommended | *(derived from JWT secret)* | Fernet key for TOTP secrets. **Set it explicitly in production.** |
| `CORS_ORIGINS` | | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated allowed origins |
| `TRUSTED_HOSTS` | | `localhost,127.0.0.1,testserver` | Comma-separated trusted hosts |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_FROM` | | `localhost` / `1025` / `noreply@saas-auth.local` | Outgoing mail (for example Mailpit in development) |
| `FRONTEND_URL` | | `http://localhost:5173` | Base URL for links in emails |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` / `GOOGLE_REDIRECT_URI` | | – | Google OIDC (planned) |

> Never commit `.env`. It is already listed in `.gitignore`.

---

## Database Migrations

Alembic migrations live in `alembic/versions/`:

| Revision | Description |
| :--- | :--- |
| `03cd45c43c62` | Core identity tables: tenants, users, roles, permissions, memberships, role_permissions |
| `d37814501f67` | Email verification tokens |
| `4224ef76bd88` | Refresh tokens |
| `75ffdcdd6f3e` | Security tables: MFA, recovery codes, API keys, audit logs, login attempts, invitations, password reset tokens |

Common commands:

```bash
alembic upgrade head                              # apply all migrations
alembic downgrade -1                              # roll back one revision
alembic revision --autogenerate -m "describe"     # create a migration from model changes
alembic current                                   # show the current revision
alembic history                                   # list revisions
```

---

## Running Tests

```bash
pytest -v
```

The suite uses `httpx.AsyncClient` with `ASGITransport` to call the app in-process. It covers registration validation and security checks in `tests/security/` (health endpoint, unauthenticated access to protected routes, tampered JWT rejection). See the roadmap for the planned integration, security and multi-tenant isolation tests.

---

## Security Design

| Concern | How it is handled |
| :--- | :--- |
| Password storage | Argon2id (`pwdlib` recommended parameters), minimum length 12 |
| Token storage | Verification, refresh, invitation, recovery and API-key secrets are stored only as **SHA-256 hashes** |
| Token entropy | `secrets.token_urlsafe(32 or 48)` |
| JWT validation | Required claims `sub`, `tid`, `role`, `type`, `jti`, `iss`, `aud`, `iat`, `exp`; algorithm pinned |
| Session theft | Refresh rotation and family-wide revocation on replay |
| Access token revocation | Redis `revoked:{jti}` denylist checked on every request |
| Account enumeration | Generic login errors; registration conflicts return generic messages |
| Race conditions | `SELECT ... FOR UPDATE` on verification tokens, refresh tokens and invitations |
| Tenant isolation | Tenant ID taken only from the validated JWT; every query is tenant-filtered; composite FKs; `app.current_tenant_id` set for RLS |
| BOLA | Cross-tenant object lookups return `404` |
| BOPLA / mass assignment | Strict Pydantic request schemas with length limits |
| Brute force | Redis fixed-window rate limiter (applied to MFA verification) |
| MFA secrets | Fernet encryption at rest |
| Secrets in logs | Tokens and verification URLs are never logged |
| HTTP hardening | `nosniff`, `DENY` framing, strict referrer policy, restrictive permissions policy, CORS allowlist |
| Traceability | `X-Request-ID` propagation and an audit log of sensitive actions |

For the full threat analysis see [`docs/SECURITY_AUDIT.md`](docs/SECURITY_AUDIT.md).

---

## Project Status & Roadmap

The core identity, RBAC, MFA enrollment and API-key features are implemented. The following items are planned or in progress, as tracked in [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md):

- [ ] Rate limiting on `login`, `register`, `verify-email` and `refresh`
- [ ] Writing the access token `jti` to the Redis denylist on logout
- [ ] Resend verification email
- [ ] MFA challenge during login, and recovery code redemption
- [ ] PostgreSQL Row-Level Security policies on tenant-scoped tables
- [ ] OIDC / OAuth2 login (Google, Microsoft) with PKCE, state and nonce
- [ ] API key authentication (`X-API-Key`) on protected routes, with `last_used_at` tracking
- [ ] Recording login attempts and auth events in `login_attempts` / `audit_logs`
- [ ] Real SMTP email delivery (Mailpit in development)
- [ ] Dockerfile for the API, plus a Compose stack with the backend, Mailpit and an Nginx reverse proxy
- [ ] Extend the frontend (`frontend/`) beyond login, register and dashboard: MFA, members, roles, API keys, audit logs
- [ ] Unit, integration, cross-tenant security and Playwright E2E tests
- [ ] CI with Ruff, Bandit, `pip-audit` and Alembic checks

---

## Further Documentation

| Document | Contents |
| :--- | :--- |
| [`AUTH_IMPLEMENTATION_PLAN.md`](AUTH_IMPLEMENTATION_PLAN.md) | Full architecture and design rationale: AuthN vs AuthZ, JWT, OAuth/OIDC, RBAC/ABAC, multi-tenancy, OWASP API Top 10 |
| [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md) | Phased delivery plan |
| [`docs/FINAL_IMPLEMENTATION_REPORT.md`](docs/FINAL_IMPLEMENTATION_REPORT.md) | Summary of completed work and verification results |
| [`docs/PROJECT_AUDIT.md`](docs/PROJECT_AUDIT.md) | Component-by-component status audit |
| [`docs/SECURITY_AUDIT.md`](docs/SECURITY_AUDIT.md) | Security findings and remediations |
