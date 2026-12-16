# Production Authentication & Authorization Implementation Plan

A complete, end-to-end architecture, database design, and step-by-step implementation guide for a production FastAPI backend based on **Module 7 (Lessons 1–14)**.

---

## 0. Module 7 — Lesson-by-Lesson Topic Breakdown

* **Lesson 1: Authentication vs Authorization**
  * Difference between AuthN ("Who are you?") and AuthZ ("What are you allowed to do?").
  * Request flow in FastAPI: Incoming request → Authentication → Authorization → Business Logic/DB.
  * Introduction to Broken Object Level Authorization (BOLA) and `403` vs `404` responses.
* **Lesson 2: Password Storage**
  * Why plaintext and fast hashes (SHA-256, MD5) are unsafe for passwords.
  * Password hashing vs encryption, unique random salts, and cost factors (`memory_cost`, `time_cost`, `parallelism`).
  * Argon2id vs bcrypt, and practical Python implementation using `pwdlib[argon2]`.
* **Lesson 3: Registration, Email Verification and Password Reset**
  * Complete user account lifecycle and generating unpredictable tokens with `secrets.token_urlsafe(32)`.
  * Storing SHA-256 hashes of high-entropy tokens (never raw tokens) in `account_tokens` with `expires_at` and single-use `used_at`.
  * Preventing account enumeration on password reset ("If an account exists, a reset link will be sent.") and revoking existing sessions on reset.
* **Lesson 4: Sessions vs JWT**
  * Stateful server-side sessions (Redis + `HttpOnly` cookie) vs stateless signed JWTs (`Authorization: Bearer`).
  * Trade-offs: immediate revocation, horizontal scaling, and server lookup.
  * Token storage security: `localStorage` (XSS risk) vs `HttpOnly`, `Secure`, `SameSite=Lax` cookies (CSRF considerations).
* **Lesson 5: JWT Anatomy, Signing Algorithms and Claims**
  * Three parts of a JWT: Header, Payload (Base64URL-encoded, **not encrypted**), and Signature.
  * Standard claims: `sub`, `iss`, `aud`, `iat`, `exp`, `nbf`, `jti`.
  * Symmetric (`HS256`) vs Asymmetric (`RS256`) signing, clock skew (`leeway`), and PyJWT implementation.
  * Common JWT mistakes: `alg: none`, missing `iss`/`aud`/`exp` validation, storing secrets in payload.
* **Lesson 6: Access Tokens and Refresh Tokens**
  * Short-lived access tokens (5–15 mins) vs longer-lived refresh tokens (days/weeks).
  * **Refresh token rotation** (issuing a new refresh token on each use and marking the old one consumed).
  * **Refresh token reuse detection** using `family_id` and atomic DB transactions to revoke compromised token families.
  * Immediate JWT revocation on logout using a Redis denylist (`revoked:{jti}` with TTL).
* **Lesson 7: OAuth 2.0, OpenID Connect, PKCE, Google Login and SSO**
  * OAuth 2.0 (delegated authorization) vs OpenID Connect / OIDC (authentication & identity via ID token).
  * Authorization Code Flow (2 stages: get code → exchange code for tokens on backend).
  * **PKCE** (`code_verifier` and `code_challenge`) to prevent authorization-code interception, plus SSO overview.
* **Lesson 8: API Keys and Service-to-Service Authentication**
  * Machine-to-machine auth for internal services (embedding, LLM inference, billing) and external developers.
  * Secure API key generation (`ak_live_<prefix>.<secret>`), showing once, and storing only the hash + metadata.
  * API keys vs JWTs, OAuth 2.0 Client Credentials Flow, and Mutual TLS (mTLS).
* **Lesson 9: RBAC, ABAC and Object-Level Authorization**
  * **RBAC** (Role-Based Access Control: Admin, Developer, Viewer) using FastAPI `Depends`.
  * **ABAC** (Attribute-Based Access Control: user department, resource status, context).
  * **Object-Level Authorization** (checking `owner_id` + resource ID together to prevent BOLA).
* **Lesson 10: Multi-Tenant Security and Tenant Isolation**
  * Multi-tenant architectures: shared DB/collections with `tenant_id`, separate DB per tenant, and hybrid.
  * Identifying tenants from validated JWT/membership (never trusting client-supplied `tenant_id`).
  * Isolating RAG vector search (`filter={"tenant_id": ...}`), cache keys, file storage, logs, and background jobs.
* **Lesson 11: OWASP API Security Top 10**
  * BOLA, Broken Authentication, Broken Object Property Level Authorization (BOPLA — fixed via strict Pydantic schemas), Unrestricted Resource Consumption (rate/token/size limits).
  * Broken Function Level Authorization, Unrestricted Access to Sensitive Business Flows, SSRF (blocking loopback/private IPs & cloud metadata), Security Misconfiguration, Improper Inventory Management, and Unsafe Consumption of APIs.
* **Lesson 12: MFA, Login Rate Limiting and Account Security**
  * Multi-Factor Authentication: TOTP authenticator apps (encrypting secrets at rest, recovery codes), FIDO2/WebAuthn passkeys, and SMS OTP.
  * Preventing brute-force attacks: distributed Redis rate limiting (by email + IP), progressive delays/temporary lockouts (avoiding permanent lockouts), and generic login errors.
* **Lesson 14: Security Testing and Common Attack Scenarios** *(Note: Lesson 13 was not included in the provided PDFs)*
  * Testing AuthN (`401` on missing/expired/tampered/revoked JWTs, `alg: none`, wrong `iss`/`aud`) and AuthZ (`403` on admin routes, `404` on BOLA).
  * Testing refresh-token replay & concurrent requests, NoSQL/SQL injection prevention, Redis rate-limit enforcement, and cross-tenant isolation.
  * Security tools: `pytest`, `httpx`, OWASP ZAP, Burp Suite, Postman, Bandit, `pip-audit`, and Semgrep.

---

## 1. Tech Stack & Database Choice

For a production authentication, authorization, and multi-tenant AI backend, use a **two-database architecture**:

1. **Primary Database: PostgreSQL** (with `SQLAlchemy` async + `alembic` migrations)
   * **Why:** Auth systems require **ACID transactions** (e.g., atomic refresh-token rotation so two simultaneous requests cannot reuse the same token) and **strict relational integrity** (foreign keys between tenants, users, memberships, and tokens).
   * *(Note: If you are building a RAG app, you can also enable the `pgvector` extension in PostgreSQL or use a dedicated vector DB like Qdrant with `tenant_id` metadata filtering.)*
2. **In-Memory Store: Redis**
   * **Why:** Needed for fast, centralized state across multiple FastAPI workers:
     * **Login rate limiting** (tracking failed attempts by email + IP).
     * **JWT revocation denylist** (storing `jti` on logout with a TTL matching the token's remaining lifetime).

---

## 2. Database Design (PostgreSQL Tables & Columns)

### A. Core Identity & Multi-Tenancy

#### 1. `tenants`
Represents organizations/companies in a multi-tenant SaaS.

| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `UUID` | Primary Key |
| `name` | `VARCHAR(255)` | Not Null |
| `slug` | `VARCHAR(100)` | Unique, Not Null |
| `is_active` | `BOOLEAN` | Default `true` |
| `created_at` | `TIMESTAMPTZ` | Default `now()` |

#### 2. `users`
Stores user identity and credentials.

| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `UUID` | Primary Key |
| `email` | `VARCHAR(255)` | Unique, Not Null (always store normalized/lowercase) |
| `name` | `VARCHAR(255)` | Not Null |
| `password_hash` | `TEXT` | Nullable (null if user only signs in via Google OIDC) |
| `is_email_verified` | `BOOLEAN` | Default `false` |
| `is_active` | `BOOLEAN` | Default `true` |
| `mfa_enabled` | `BOOLEAN` | Default `false` |
| `created_at` | `TIMESTAMPTZ` | Default `now()` |
| `updated_at` | `TIMESTAMPTZ` | Default `now()` |

#### 3. `tenant_memberships`
Links users to tenants and defines their **RBAC role** per tenant.

| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `UUID` | Primary Key |
| `tenant_id` | `UUID` | Foreign Key -> `tenants.id` (On Delete Cascade) |
| `user_id` | `UUID` | Foreign Key -> `users.id` (On Delete Cascade) |
| `role` | `VARCHAR(50)` | Not Null (`admin`, `developer`, `viewer`) |
| `department` | `VARCHAR(100)` | Optional (useful for ABAC policies) |
| `created_at` | `TIMESTAMPTZ` | Default `now()` |
| **Index** | | `UNIQUE(tenant_id, user_id)` |

---

### B. Tokens, Sessions & MFA

#### 4. `account_tokens`
Used for **email verification** and **password reset** (single-use, hashed).

| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `UUID` | Primary Key |
| `user_id` | `UUID` | Foreign Key -> `users.id` (On Delete Cascade) |
| `token_hash` | `VARCHAR(64)` | Unique, Not Null (SHA-256 hex digest of raw token) |
| `purpose` | `VARCHAR(50)` | Not Null (`email_verification`, `password_reset`) |
| `expires_at` | `TIMESTAMPTZ` | Not Null |
| `used_at` | `TIMESTAMPTZ` | Nullable (set atomically when consumed) |
| `created_at` | `TIMESTAMPTZ` | Default `now()` |

#### 5. `refresh_tokens`
Supports **refresh token rotation** and **reuse detection** via `family_id`.

| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `UUID` | Primary Key |
| `user_id` | `UUID` | Foreign Key -> `users.id` (On Delete Cascade) |
| `tenant_id` | `UUID` | Foreign Key -> `tenants.id` (On Delete Cascade) |
| `family_id` | `UUID` | Not Null, Indexed (groups rotated tokens together) |
| `token_hash` | `VARCHAR(64)` | Unique, Not Null (SHA-256 of refresh token) |
| `status` | `VARCHAR(20)` | Not Null (`active`, `consumed`, `revoked`) |
| `expires_at` | `TIMESTAMPTZ` | Not Null |
| `created_at` | `TIMESTAMPTZ` | Default `now()` |

#### 6. `mfa_secrets` & `mfa_recovery_codes`
* **`mfa_secrets`**: `id (UUID PK)`, `user_id (UUID FK, Unique)`, `encrypted_secret (TEXT)` (encrypt at rest with Fernet/AES), `created_at (TIMESTAMPTZ)`.
* **`mfa_recovery_codes`**: `id (UUID PK)`, `user_id (UUID FK)`, `code_hash (VARCHAR(64))`, `used_at (TIMESTAMPTZ Nullable)`.

---

### C. Service-to-Service & Protected Resources

#### 7. `api_keys`
For external developers or internal service-to-service auth.

| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `UUID` | Primary Key |
| `tenant_id` | `UUID` | Foreign Key -> `tenants.id` |
| `key_prefix` | `VARCHAR(32)` | Unique, Not Null (e.g., `ak_live_abc123` for fast lookup) |
| `secret_hash` | `VARCHAR(64)` | Not Null (SHA-256 of the secret part) |
| `scopes` | `JSONB` | Default `[]` (e.g., `["embeddings:write"]`) |
| `is_active` | `BOOLEAN` | Default `true` |
| `expires_at` | `TIMESTAMPTZ` | Nullable |
| `created_at` | `TIMESTAMPTZ` | Default `now()` |

#### 8. `conversations` (Example Protected Resource)
Demonstrates **BOLA prevention** and **Multi-Tenant Isolation**.

| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `UUID` | Primary Key |
| `tenant_id` | `UUID` | Foreign Key -> `tenants.id`, Indexed |
| `owner_id` | `UUID` | Foreign Key -> `users.id`, Indexed |
| `title` | `VARCHAR(255)` | Not Null |
| `created_at` | `TIMESTAMPTZ` | Default `now()` |

---

### D. Redis Key Design
* **JWT Denylist:** `revoked:{jti}` → value `"1"`, `EX` = remaining seconds until JWT `exp`.
* **Login Rate Limit (Email):** `login:failed:email:{normalized_email}` → integer counter, `EX` = `900` (15 mins).
* **Login Rate Limit (IP):** `login:failed:ip:{client_ip}` → integer counter, `EX` = `900`.

---

## 3. Recommended Project Structure

```text
app/
├── main.py                  # FastAPI app, CORS, rate-limit/security middleware
├── core/
│   ├── config.py            # Pydantic BaseSettings (env vars, secrets)
│   ├── database.py          # Async SQLAlchemy engine & session dependency
│   ├── redis.py             # Async Redis client
│   └── security.py          # Argon2id hashing, SHA-256 helpers, JWT encode/decode
├── models/                  # SQLAlchemy ORM models (tables above)
├── schemas/                 # Pydantic request/response schemas (prevents BOPLA!)
├── api/
│   ├── deps.py              # get_current_user, require_permission, tenant checks
│   └── routes/
│       ├── auth.py          # register, verify-email, login, refresh, logout, reset
│       ├── oauth.py         # /auth/google/login, /auth/google/callback
│       ├── mfa.py           # /mfa/setup, /mfa/verify
│       ├── api_keys.py      # create & revoke API keys
│       └── conversations.py # CRUD with tenant_id + owner_id checks
└── tests/                   # pytest + httpx security test suite
```

---

## 4. Step-by-Step Implementation Plan

Follow these phases in order. Test each phase before moving to the next.

### Phase 1: Project Setup & Core Infrastructure
1. **Install dependencies:**
   ```bash
   pip install fastapi uvicorn sqlalchemy[asyncio] asyncpg alembic pydantic-settings "pwdlib[argon2]" PyJWT redis httpx pytest pytest-asyncio pyotp
   ```
2. **Environment Config (`core/config.py`):** Load `DATABASE_URL`, `REDIS_URL`, `JWT_SECRET_KEY` (or RS256 private/public keys), `JWT_ISSUER`, `JWT_AUDIENCE`, `ENCRYPTION_KEY`. Never hardcode secrets.
3. **Database & Migrations:** Set up `database.py` and run `alembic init` to create and apply the tables from Section 2.

### Phase 2: Password Storage & Account Lifecycle (Lessons 2 & 3)
1. **Password Hashing (`core/security.py`):**
   * Use `PasswordHash.recommended()` from `pwdlib[argon2]` for `hash_password()` and `verify_password()`.
2. **Registration (`POST /auth/register`):**
   * Validate input with Pydantic; normalize `email = email.lower().strip()`.
   * Check if email exists; hash password with Argon2id; insert into `users` (`is_email_verified=False`).
   * Generate token via `secrets.token_urlsafe(32)`, store `hashlib.sha256(token.encode()).hexdigest()` in `account_tokens` (`purpose="email_verification"`, `expires_at=now + 1h`).
   * Send raw token in verification link.
3. **Email Verification & Password Reset:**
   * Hash incoming token, look up in `account_tokens` where `used_at IS NULL` and `expires_at > now()`.
   * Atomically set `used_at = now()`.
   * For password reset (`POST /auth/forgot-password`), **always return** `{"message": "If an account exists, a reset link will be sent."}` to prevent account enumeration. On reset, revoke all active `refresh_tokens` for that user.

### Phase 3: Login, JWTs & Rate Limiting (Lessons 4, 5, 12)
1. **Rate Limiting (`POST /auth/login`):**
   * Before checking the password, check Redis `login:failed:email:{email}` and `login:failed:ip:{ip}`. If `>= 5`, return `429 Too Many Requests`.
   * On failed login, atomically `INCR` both keys and set `EXPIRE 900`. Return generic `401 Invalid credentials`.
   * On success, `DELETE` the failure keys.
2. **JWT Creation (`core/security.py`):**
   * Include `sub` (user_id), `tenant_id`, `role`, `iss`, `aud`, `iat`, `exp` (15 minutes), and `jti` (`str(uuid.uuid4())`).
   * Sign with `HS256` (single service) or `RS256` (microservices).
3. **JWT Verification (`api/deps.py` -> `get_current_user`):**
   * Explicitly pass `algorithms=["HS256"]` (prevents algorithm confusion), `issuer`, `audience`, `leeway=30`, and `options={"require": ["sub", "exp", "iat", "iss", "aud", "jti"]}`.
   * Check Redis for `revoked:{jti}`. If present, raise `401`.

### Phase 4: Refresh Token Rotation & Logout (Lesson 6)
1. **Issue Refresh Token on Login:**
   * Generate `secrets.token_urlsafe(48)`, hash with SHA-256, store in `refresh_tokens` with a new `family_id`, `status="active"`, `expires_at=now + 7d`.
   * Return access token in JSON (held in memory) and refresh token in an `HttpOnly`, `Secure`, `SameSite=Lax` cookie.
2. **Refresh Endpoint (`POST /auth/refresh`):**
   * Hash incoming refresh token and look it up inside a **PostgreSQL transaction** (`SELECT ... FOR UPDATE`).
   * **Reuse Detection:** If `status == "consumed"` or `"revoked"`, immediately update **all** rows with that `family_id` to `status="revoked"`, commit, and return `401`.
   * **Normal Rotation:** Mark current token `status="consumed"`, insert a new `active` token with the same `family_id`, and issue a new access token + refresh cookie.
3. **Logout (`POST /auth/logout`):**
   * Add access token's `jti` to Redis `revoked:{jti}` with TTL = `exp - now`.
   * Revoke the refresh token family in PostgreSQL and clear the cookie.

### Phase 5: Authorization & Multi-Tenant Isolation (Lessons 9 & 10)
1. **RBAC Dependency (`api/deps.py`):**
   * Build `require_permission(permission: str)` (e.g., `"users:delete"`) that maps `current_user.role` to allowed permissions and raises `403 Forbidden` if missing.
2. **BOLA & Tenant Isolation (`api/routes/conversations.py`):**
   * **Never** accept `tenant_id` or `owner_id` from the request body. Always use `current_user.tenant_id` and `current_user.id` from the validated JWT.
   * Every DB query must filter by both:
     `WHERE id = :conv_id AND tenant_id = :tenant_id AND owner_id = :user_id`
   * If not found, return `404 Not Found`.
3. **Prevent BOPLA (Lesson 11):**
   * Use strict Pydantic schemas (e.g., `UpdateProfileRequest(name: str)`) so users cannot pass `"role": "admin"`.

### Phase 6: MFA & Google OIDC (Lessons 7 & 12)
1. **TOTP MFA:** Use `pyotp` to generate a secret, encrypt it before saving to `mfa_secrets`, and verify 6-digit codes during login before issuing tokens.
2. **Google Login (OIDC + PKCE):**
   * `GET /auth/google/login`: Generate `code_verifier` and `code_challenge`, store `code_verifier` + `state` in Redis, redirect to Google.
   * `GET /auth/google/callback`: Exchange `code` + `code_verifier` with Google, validate Google's `id_token` signature/issuer/audience, find-or-create the user in `users`, and issue **your** app's access + refresh tokens.

### Phase 7: API Keys for Service-to-Service Auth (Lesson 8)
1. **Key Format:** `ak_live_{prefix}.{secret}`.
2. **Creation:** Show the full key **once**. Store `key_prefix` and `SHA-256(secret)` in `api_keys`.
3. **Verification Dependency:** Extract `X-API-Key` header, split prefix/secret, look up by `key_prefix`, compare `hmac.compare_digest(sha256(secret), stored_hash)`, check `is_active` and `expires_at`.

### Phase 8: Security Testing (Lesson 14)
Write automated `pytest` + `httpx` tests covering:
* **AuthN:** Missing, expired, tampered, wrong-audience, wrong-issuer, and `alg: none` JWTs return `401`.
* **Revocation & Rotation:** Logged-out JWTs return `401`; reusing an old refresh token revokes the entire `family_id`.
* **AuthZ & BOLA:** Normal user calling `DELETE /admin/users/{id}` returns `403`; User A requesting User B's conversation returns `404`.
* **Multi-Tenancy:** Tenant A cannot query Tenant B's documents, conversations, or cache keys.
* **Rate Limiting:** 6th failed login attempt returns `429`.
