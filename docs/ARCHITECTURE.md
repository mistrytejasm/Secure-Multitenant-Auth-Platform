# Architecture

```
Browser (React SPA) ──/api──▶ Vite dev proxy / nginx ──▶ FastAPI ──▶ PostgreSQL 17 (RLS)
      ▲  access token in memory                            │   └──▶ Redis (rate limits, denylist,
      └─ refresh token: HttpOnly cookie                    │          MFA replay, single-use challenges)
                                                           └──▶ SMTP (Mailpit in dev)
```

## Backend layers

| Layer | Responsibility |
|---|---|
| `api/v1/endpoints` | HTTP concerns only: validation (Pydantic, `extra="forbid"`), rate limits, cookies, status codes |
| `api/deps.py` | Builds an `AuthContext` (user or API key, organization, membership, role, permissions); `require_permission(...)` audits and rejects denials |
| `services/` | Business rules and transactions: auth, MFA, RBAC, memberships/invitations, API keys, audit, email |
| `db/session.py` | Async engine. Every connection runs `SET ROLE saas_app`, and every transaction applies the tenant context through `set_config(..., true)` |
| `models/` | SQLAlchemy 2 declarative models |
| `core/` | Settings, JWT and hashing, Redis token store, rate limiting, crypto, exceptions, logging |
| `middleware/` | Request ID and security headers |

### Request lifecycle (bearer token)

1. Decode the JWT: pinned algorithm, issuer and audience, required claims, `type=access`.
2. Check the Redis denylist (`jti`) and the per-user revocation cutoff.
3. Load the user (active and verified).
4. `set_tenant_context(db, tid)`. From here on PostgreSQL only returns rows of that organization.
5. Load the active membership, its role and permissions *from the database*, so role changes apply immediately.
6. The endpoint dependency checks the permission. A denial is written to `audit_logs` (`authz.denied`) and returns 403.

### Tenant isolation, two independent layers

1. **Application:** every query filters by `ctx.tenant.id`, and IDs from other organizations return 404.
2. **Database:** `ENABLE` + `FORCE ROW LEVEL SECURITY` on `roles`, `tenant_memberships`, `api_keys`,
   `invitations`, `audit_logs`, with policy
   `current_setting('app.rls_bypass') = 'on' OR tenant_id = current_setting('app.current_tenant_id')::uuid`.
   - Sessions are fail-closed by default.
   - Cross-tenant work (login, registration, invitation acceptance, API-key lookup) opts in explicitly with `set_system_context`.

### Sessions & tokens

- **Access token:** JWT with `sub`, `tid`, `role`, `jti`, `type`, `iat`, `exp`, `iss`, `aud`; 15 minutes.
- **Refresh token:** 256-bit random value stored as SHA-256 and grouped in a *family*.
  - Each refresh rotates the token.
  - Presenting a rotated token after the 5 s grace window revokes the whole family and is audited.
- **MFA challenge:** a JWT of `type=mfa_challenge`, consumed once through Redis `SET NX`.

## Frontend

| Path | Purpose |
|---|---|
| `src/lib/api.ts` | Axios client: in-memory access token, cookie transport, CSRF header, single-flight refresh on 401 |
| `src/auth/AuthContext.tsx` | Session bootstrap from the cookie, login state machine (credentials → organization → MFA), switching, logout; `Can` gate |
| `src/auth/guards.tsx` | `RequireAuth`, `GuestOnly` (honours a safe `?next=`), `RequirePermission` |
| `src/components/` | Design system: buttons, fields, password strength, modal, confirm, toast, dropdown, skeletons; app and auth layouts |
| `src/pages/` | Public pages and dashboard pages |
| `src/styles/global.css` | Design tokens with light and dark themes, responsive rules, motion with reduced-motion support |

Permission checks in the UI only hide controls. The API remains the authority.
