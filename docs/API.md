# API reference

Base path: `/api/v1`. Interactive OpenAPI docs are served at `/docs` outside production.

**Authentication**
- **Bearer** — `Authorization: Bearer <access JWT>`. The token is scoped to exactly one organization.
- **API key** — `X-API-Key: ak_live_<id>.<secret>`. Only endpoints that allow it (not `/users/me`, MFA, or key creation).
- **Browser mode** — send `X-Token-Transport: cookie` on login, refresh, logout and similar calls. The refresh token is then set as an
  HttpOnly cookie instead of returned in JSON. Cookie-based `/auth/refresh` and `/auth/logout` require
  `X-CSRF-Token` to equal the `csrf_token` cookie.

**Errors:** `{"detail": "..."}` (validation: `{"detail": [{loc, msg, ...}]}`). Every response carries `X-Request-ID`.
A 429 includes `Retry-After`.

## Auth — `/auth`

| Method & path | Body | Notes |
|---|---|---|
| `POST /register` | `name, email, password, company_name` | **202**, identical for new and existing emails. Sends a verification email. |
| `POST /verify-email` | `token` | Single-use, 30 min. |
| `POST /resend-verification` | `email` | **202**, generic. Invalidates older links. |
| `POST /login` | `email, password, tenant_slug?` | `status` is `authenticated` (tokens), `mfa_required` (`mfa_token`) or `tenant_selection_required` (`tenants[]`). 403 if the email is unverified, but only after the correct password. |
| `POST /login/mfa` | `mfa_token, code \| recovery_code` | Challenge is single-use and expires in 5 min. |
| `POST /switch-tenant` | `tenant_slug` | Issues a session for another organization you belong to. |
| `POST /refresh` | `refresh_token` (or cookie) | Rotates. A replayed token revokes the whole family. |
| `POST /logout` | `refresh_token?` (or cookie) | Revokes the family and denylists the access token. |
| `POST /logout-all` | — | Revokes every session and access token of the user. |
| `GET /sessions` | — | Active refresh-token families (device, IP, organization, current). |
| `DELETE /sessions/{id}` | — | Sign out one device. |
| `POST /forgot-password` | `email` | **202**, generic. 15-min single-use link. |
| `POST /reset-password` | `token, new_password` | Revokes all sessions. |
| `POST /change-password` | `current_password, new_password` | Revokes all sessions and returns a fresh session for this device. |

## User & MFA

| Method & path | Auth | Notes |
|---|---|---|
| `GET /users/me` | user | Profile, current organization, role, permissions, all memberships. |
| `PATCH /users/me` | user | `name`. |
| `GET /mfa/status` | user | `enabled`, `recovery_codes_remaining`. |
| `POST /mfa/setup` | user | `secret`, `provisioning_uri`, `qr_code` (SVG data URI). |
| `POST /mfa/verify-setup` | user | `code`. Enables MFA and returns 8 recovery codes once. |
| `POST /mfa/disable` | user | `password` + `code` or `recovery_code`. |
| `POST /mfa/recovery-codes` | user | `password, code`. Regenerates the codes. |

## Organization administration

| Method & path | Permission |
|---|---|
| `GET /permissions` | `roles:read` |
| `GET /roles` · `POST /roles` · `PATCH /roles/{id}` · `DELETE /roles/{id}` | `roles:read` · `roles:create` · `roles:update` · `roles:delete` |
| `GET /memberships` | `memberships:read` |
| `PATCH /memberships/{id}` (`role_id`, `status`) | `memberships:update` |
| `DELETE /memberships/{id}` | `memberships:remove` |
| `GET /invitations` · `POST /invitations` · `DELETE /invitations/{id}` | `memberships:invite` |
| `POST /invitations/accept` (`token`) | any signed-in user whose email matches the invitation |
| `GET /api-keys` · `POST /api-keys` | `api_keys:create` (creating a key needs a user session, not an API key) |
| `DELETE /api-keys/{id}` | `api_keys:revoke` |
| `GET /tenants/current` · `PATCH /tenants/current` | `settings:read` · `settings:update` |
| `GET /audit-logs?limit&offset&event_type` | `audit_logs:read` → `{items, total, limit, offset}` |

On top of the permission check, these rules are enforced:
- Role changes can only grant permissions the caller holds.
- A caller can't act on their own role or membership.
- A caller can't manage a member whose role outranks theirs.
- System roles are immutable.
- The last Admin is protected.
- Resources of other organizations return **404**.

## Health

`GET /health` and `/health/live` (process up), `GET /health/ready` (database and Redis reachable, otherwise 503).

## Permissions catalogue

`users:{read,create,update,delete}`, `roles:{read,create,update,delete}`,
`memberships:{read,invite,update,remove}`, `settings:{read,update}`, `audit_logs:read`,
`api_keys:{create,revoke}`.
