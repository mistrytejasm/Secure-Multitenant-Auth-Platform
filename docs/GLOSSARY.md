# Glossary

Alphabetical. "Here" means how the term applies in this project. Chapter references point to the
[learning guide](COMPLETE_PROJECT_LEARNING_GUIDE.md).

| Term | Definition | Here |
|---|---|---|
| **401 Unauthorized** | HTTP status for missing or invalid authentication | Bad, expired or revoked token; triggers the SPA's silent refresh (Ch 16) |
| **403 Forbidden** | Authenticated but not allowed | Missing permission, no active membership, CSRF failure, escalation attempts |
| **404 Not Found** | Resource doesn't exist *for the caller* | Used for other tenants' objects so existence isn't revealed |
| **409 Conflict** | The request conflicts with current state | Duplicate role name, role in use, last-Admin rule, existing member |
| **422 Unprocessable Content** | Request body validation failed | Pydantic errors, unknown fields (`extra="forbid"`) |
| **429 Too Many Requests** | Rate limit exceeded | With a `Retry-After` header (Ch 21) |
| **Access token** | Short-lived credential sent on each request | HS256 JWT, 15 min, `Authorization: Bearer` (Ch 10) |
| **after_begin hook** | SQLAlchemy session event fired when a transaction starts | Applies the RLS tenant/bypass settings (Ch 19) |
| **Alembic** | Migration tool for SQLAlchemy | 6 revisions in `backend/alembic/versions` (Ch 6) |
| **alg confusion / alg none** | JWT attacks that abuse the `alg` header | Prevented by pinning `algorithms=[...]` |
| **API key** | Long-lived machine credential | `ak_live_<prefix>.<secret>`, hashed, scoped, expiring (Ch 20) |
| **Argon2id** | Memory-hard password hashing algorithm | Via `pwdlib PasswordHash.recommended()` (Ch 3, 7) |
| **ASGI** | Async Python web server interface | Uvicorn runs the FastAPI app |
| **Audit log** | Append-only record of security events | `audit_logs` table, 31 event types (Ch 35) |
| **AuthContext** | Dataclass with tenant, user, membership, role, API key, permissions | Built by `get_auth_context` (Ch 18) |
| **Authentication (AuthN)** | Proving identity | Passwords, TOTP, JWTs, API keys (Ch 16) |
| **Authorization (AuthZ)** | Deciding what an identity may do | RBAC + tenant scoping (Ch 16–19) |
| **BackgroundTasks** | FastAPI feature to run work after the response | Sends emails; not durable |
| **Bearer token** | Whoever holds it can use it | Why access tokens are short-lived and kept in memory |
| **BOLA / IDOR** | Broken Object Level Authorization / Insecure Direct Object Reference | Blocked by tenant-filtered lookups + RLS (Ch 19) |
| **BYPASSRLS** | Postgres role attribute that ignores RLS | The `saas_app` role is `NOBYPASSRLS` |
| **Claim** | A field in a JWT payload | `sub`, `tid`, `role`, `type`, `jti`, `iss`, `aud`, `iat`, `exp` |
| **Composite foreign key** | FK over several columns | `(role_id, tenant_id) → roles(id, tenant_id)` |
| **Constant-time comparison** | Comparison whose duration doesn't depend on where strings differ | `hmac.compare_digest` for CSRF and API key hashes |
| **CORS** | Browser rules for cross-origin requests | Explicit origins with credentials; `*` forbidden in production |
| **CSP** | Content-Security-Policy header limiting what a page may load | `default-src 'none'` on the API; strict policy in nginx |
| **CSRF** | A forged cross-site request using the victim's cookies | SameSite=Strict + double-submit token (Ch 11) |
| **Dependency injection** | Supplying a function's inputs from outside | FastAPI `Depends()` |
| **Double-submit cookie** | CSRF defence: a cookie value echoed in a header | `csrf_token` cookie ↔ `X-CSRF-Token` header |
| **Dummy hash** | A hash verified when a user doesn't exist | Equalises login timing (Ch 9) |
| **Enumeration** | Discovering which accounts exist | Prevented by generic responses (Ch 7, 9, 13) |
| **Fail closed / fail open** | Deny / allow when a dependency fails | Production fails closed when Redis is down |
| **Family (token family)** | All refresh tokens from one login | `refresh_tokens.family_id` (Ch 11) |
| **Fernet** | Authenticated symmetric encryption (AES-CBC + HMAC) | Encrypts TOTP secrets |
| **FORCE ROW LEVEL SECURITY** | Applies RLS to the table owner too | Set on all 5 tenant tables |
| **Grace window** | Short period where a just-rotated token is rejected without revoking the family | 5 s (`REFRESH_REUSE_GRACE_SECONDS`) |
| **HSTS** | Forces HTTPS in browsers | Sent when `COOKIE_SECURE=true` |
| **HttpOnly** | Cookie flag that hides the cookie from JavaScript | On the refresh-token cookie |
| **iat / exp** | Issued-at / expiry claims | `iat` is compared with the per-user revocation cutoff |
| **iss / aud** | Issuer / audience claims | `saas-auth-api` / `saas-api` by default |
| **jti** | Unique JWT ID | Used for single-token revocation in Redis |
| **JWT** | JSON Web Token: header.payload.signature | Access and MFA-challenge tokens |
| **Lifespan** | FastAPI startup/shutdown hook | Creates and closes the Redis client and DB pool |
| **Mass assignment** | Clients setting fields they shouldn't | Blocked by `extra="forbid"` |
| **MFA** | Multi-factor authentication | TOTP + recovery codes (Ch 14) |
| **MFA challenge token** | Short JWT proving step 1 of login | `type=mfa_challenge`, 5 min, single-use |
| **Membership** | User ↔ tenant link with a role and status | `tenant_memberships` |
| **Mailpit** | Local SMTP catcher with a web UI | Ports 1025/8025 |
| **Multi-tenancy** | Many customers sharing one deployment | Shared schema + `tenant_id` + RLS |
| **Opaque token** | Random string with no readable content | Refresh, verification, reset and invitation tokens |
| **Permission** | A named capability | 17 codes like `roles:create` (Ch 17) |
| **PKCE** | OAuth extension protecting the authorization-code flow | Mentioned only for the SSO design; **not implemented** |
| **Pydantic** | Data validation library | Request/response schemas, settings |
| **Rate limiting** | Capping request frequency | Redis fixed windows (Ch 21) |
| **RBAC** | Role-Based Access Control | Users → roles → permissions per tenant |
| **Recovery code** | Single-use backup MFA code | 8 per user, SHA-256 stored |
| **Redis** | In-memory key–value store | Rate limits, denylist, one-time markers |
| **Refresh token** | Long-lived credential used only to get new access tokens | Opaque, hashed, rotated, 7 days (Ch 11) |
| **Request ID** | Correlation ID for one request | `X-Request-ID` header, included in logs |
| **Reuse detection** | Detecting replay of a consumed refresh token | Revokes the family + audit event |
| **Revocation** | Invalidating a credential before expiry | DB for refresh tokens; Redis for access tokens |
| **RLS** | PostgreSQL Row-Level Security | `tenant_isolation` policy (Ch 19) |
| **Role** | Named bundle of permissions in a tenant | Admin/Member (system) + custom |
| **Rotation** | Replacing a credential on each use | Every `/auth/refresh` |
| **Row lock (`FOR UPDATE`)** | Locks selected rows until the transaction ends | Used on token consumption |
| **SameSite** | Cookie attribute controlling cross-site sending | `Strict` on both auth cookies |
| **Scope** | A permission granted to an API key | Must be ⊆ the creator's permissions |
| **SET NX** | Redis "set if not exists" | One-time markers for TOTP codes and MFA challenges |
| **`set_config(..., true)`** | Postgres transaction-local setting | Carries the tenant ID for RLS |
| **Single-flight** | Sharing one in-progress operation among callers | The frontend refresh promise |
| **Slug** | URL-friendly identifier | Tenant slug `name-<8 hex>`, used at login |
| **SPA** | Single-page application | The React frontend |
| **StrictModel** | Base Pydantic model with `extra="forbid"` | All request bodies |
| **System context** | RLS bypass for trusted flows | `set_system_context` (Ch 19) |
| **System role** | Built-in, immutable role | Admin, Member |
| **Tenant** | A customer organisation | `tenants` row; `tid` claim |
| **Tenant context** | The tenant a DB session is restricted to | `set_tenant_context` |
| **Timing attack** | Inferring secrets from response times | Mitigated with a dummy hash and constant-time compares |
| **TOTP** | Time-based one-time password (RFC 6238) | 6 digits, 30 s step, ±1 window |
| **TrustedHostMiddleware** | Rejects unexpected `Host` headers | `TRUSTED_HOSTS` |
| **UUID** | 128-bit identifier | All primary keys (v4) |
| **validate_grant** | Escalation guard | Requested ⊆ the actor's permissions |
| **WebAuthn / passkeys** | Phishing-resistant authentication | **Not implemented** |
| **XSS** | Injected script running in the page | Mitigated by CSP; HttpOnly limits token theft |
