# Database Schema Explained

Companion to [Chapter 6](COMPLETE_PROJECT_LEARNING_GUIDE.md#chapter-6--database-design-and-migrations) of the learning guide.
Source of truth: [backend/app/models/](../backend/app/models) and [backend/alembic/versions/](../backend/alembic/versions).

---

## 1. Conventions used by every table

| Convention | Implementation | Why |
|---|---|---|
| UUID primary key `id` | `UUIDPrimaryKeyMixin`: `Uuid(as_uuid=True)`, `default=uuid.uuid4` ([base.py](../backend/app/models/base.py)) | Non-enumerable IDs; generated in Python without a round trip |
| `created_at`, `updated_at` | `TimestampMixin`: `DateTime(timezone=True)`, `server_default=now()`, `onupdate=now()` | Auditing; always timezone-aware |
| Secrets as hashes | `token_hash`, `secret_hash`, `code_hash`: `String(64)` (SHA-256 hex) | A DB leak doesn't yield usable tokens |
| Passwords | `password_hash` as `Text` (Argon2id PHC string) | Variable length; embeds its own parameters and salt |
| Status as short strings | `status` `String(20/32)` | Simple; validated by Pydantic schemas at the API edge |

`role_permissions` is the exception: it has a composite primary key and only `created_at`.

---

## 2. The tables

Legend: **PK** primary key · **FK** foreign key (ON DELETE action) · **U** unique · **IX** indexed · **RLS** forced row-level security.

### 2.1 `tenants`: organisations (global, no RLS)

| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | uuid | PK | |
| name | varchar(255) | not null | Shown in the UI; editable with `settings:update` |
| slug | varchar(100) | **U**, IX | `lowercase-name-<8 hex>`, generated at registration; used for login tenant selection |
| is_active | bool | default true | `false` immediately blocks every member (403) and refresh (401) |
| created_at / updated_at | timestamptz | | |

### 2.2 `users`: global identities (no RLS)

| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | uuid | PK | |
| email | varchar(255) | **U**, IX, `CHECK (email = lower(email))` (`ck_users_email_lowercase`) | Normalised in code too |
| name | varchar(255) | not null | |
| password_hash | text | **nullable** | Always set today; nullable would allow future federated users (not implemented) |
| is_email_verified | bool | default false | Login requires true |
| is_active | bool | default true | `false` → 401 on every request |
| mfa_enabled | bool | default false | |

A user can belong to many tenants through `tenant_memberships`.

### 2.3 `permissions`: global catalogue (no RLS)

| Column | Type | Constraints |
|---|---|---|
| id | uuid | PK |
| code | varchar(150) | **U**, IX |
| description | text | |

Seeded with the 17 codes by migration `a7c3e9d2b4f1`; `ensure_permissions_seeded()` also inserts any
that are missing at runtime. The codes are listed in [AUTHORIZATION_AND_RBAC.md](AUTHORIZATION_AND_RBAC.md).

### 2.4 `roles`: per-tenant roles (**RLS**)

| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | FK → tenants (CASCADE), IX | |
| name | varchar(100) | `UNIQUE (tenant_id, name)` `uq_roles_tenant_name` | The service also checks case-insensitively |
| description | text | | |
| is_system | bool | default false | Admin/Member = true → immutable |
| — | — | `UNIQUE (id, tenant_id)` `uq_roles_id_tenant` | Target of the composite FK below |

### 2.5 `role_permissions`: role ↔ permission (no RLS of its own)

| Column | Type | Constraints |
|---|---|---|
| role_id | uuid | PK part, FK → roles (CASCADE) |
| permission_id | uuid | PK part, FK → permissions (CASCADE) |
| created_at | timestamptz | |

There's no `tenant_id`; it's reached through a role ID, and roles are RLS-protected. Replaced wholesale on role update.

### 2.6 `tenant_memberships`: user ↔ tenant with a role (**RLS**)

| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | FK → tenants (CASCADE), IX | |
| user_id | uuid | FK → users (CASCADE), IX | |
| role_id | uuid | **composite FK `(role_id, tenant_id)` → `roles(id, tenant_id)` ON DELETE RESTRICT** (`fk_membership_role_tenant`) | The role must belong to the same tenant |
| department | varchar(100) | nullable | ⚠️ **Unused**: nothing reads or writes it |
| status | varchar(20) | default `active` | `active` / `suspended` (set via `PATCH /memberships/{id}`) |
| — | — | `UNIQUE (tenant_id, user_id)` `uq_membership_tenant_user` | One membership per user per tenant |
| — | — | `UNIQUE (id, tenant_id)` `uq_membership_id_tenant` | Allows future composite references |

### 2.7 `invitations` (**RLS**)

| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | FK → tenants (CASCADE), IX | |
| email | varchar(255) | IX | Lowercased by the service; must equal the accepting user's email |
| role_id | uuid | FK → roles (**CASCADE**), single-column | ⚠️ Not composite; the tenant match is enforced by the service and RLS. Deleting a role deletes its invitations |
| invited_by_user_id | uuid | FK → users (CASCADE) | |
| token_hash | varchar(64) | **U** | Raw token only in the email |
| status | varchar(32) | default `pending` | `pending` → `accepted` / `revoked` |
| expires_at | timestamptz | | now + 7 days |
| accepted_at | timestamptz | nullable | |

### 2.8 `api_keys` (**RLS**)

| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | FK → tenants (CASCADE), IX | |
| created_by_user_id | uuid | FK → users (CASCADE) | Deleting the user deletes their keys |
| name | varchar(100) | | |
| key_prefix | varchar(32) | **U** | `ak_live_<8 hex>`; lookup key |
| secret_hash | varchar(64) | | SHA-256 of the secret part |
| scopes | json | default `[]` | List of permission codes |
| is_active | bool | default true | Revoke = false |
| expires_at | timestamptz | nullable | Default now + 90 days |
| last_used_at | timestamptz | nullable | Updated on every use |

### 2.9 `audit_logs` (**RLS**)

| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | FK → tenants (**SET NULL**), nullable, IX | NULL for user-level events |
| user_id | uuid | FK → users (**SET NULL**), nullable, IX | The record outlives the user |
| event_type | varchar(100) | IX | e.g. `auth.login_succeeded` (31 types, see the [cheat sheet](COMPLETE_PROJECT_LEARNING_GUIDE.md#chapter-35--cheat-sheet)) |
| ip_address | varchar(64) | | |
| user_agent | varchar(255) | | |
| details | json | default `{}` | Must never contain secrets |

Rows with `tenant_id = NULL` are only visible in system (bypass) context.

### 2.10 `refresh_tokens` (no RLS)

| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | uuid | PK | |
| user_id | uuid | FK → users (CASCADE), IX | |
| tenant_id | uuid | FK → tenants (CASCADE), IX | The session's tenant |
| token_hash | varchar(64) | **U** | |
| family_id | uuid | IX | One per login / tenant switch / password change |
| expires_at | timestamptz | | now + 7 days at issue |
| revoked_at | timestamptz | nullable | Set on rotation, logout, revocation, expiry, or reuse |
| replaced_by_id | uuid | FK → refresh_tokens.id (self) | Set only by rotation; gates the grace window |
| user_agent / ip_address | varchar(255/64) | | Display only |
| — | — | IX `ix_refresh_tokens_user_active (user_id, revoked_at)` | Fast "active sessions of a user" |

### 2.11 `email_verification_tokens` and `password_reset_tokens` (no RLS)

Identical shape: `user_id` FK → users (CASCADE, IX), `token_hash` varchar(64) **U**, `expires_at`, `used_at` (nullable).
Lifetimes: 30 min and 15 min. Issuing a new one marks the older unused ones as used.

### 2.12 `mfa_methods` (no RLS)

`user_id` FK → users (CASCADE) **U** (one method per user), `method_type` (default `totp`),
`encrypted_secret` text (Fernet), `is_verified` bool.

### 2.13 `mfa_recovery_codes` (no RLS)

`user_id` FK → users (CASCADE, IX), `code_hash` varchar(64), `used_at` (nullable). 8 per user; regenerating deletes and replaces them.

### 2.14 `login_attempts` (no RLS)

`email` varchar(255) IX, `ip_address` varchar(64) IX, `succeeded` bool, `failure_reason`
(`unknown_email`, `bad_password`, `user_inactive`, `email_unverified`, `no_active_membership`).
There's no FK to users, so attempts on unknown emails are recorded too. ⚠️ No retention or cleanup job.

---

## 3. Relationship diagram

```
tenants 1─* roles 1─* role_permissions *─1 permissions
   │          │ (id,tenant_id)
   │          └───────────────┐ composite FK (RESTRICT)
   1                          ▼
   *── tenant_memberships *───1 users 1─* refresh_tokens *─1 tenants
   *── invitations ──role_id──► roles      1─* email_verification_tokens
   *── api_keys ──created_by──► users      1─* password_reset_tokens
   *── audit_logs (SET NULL) ─► users      1─1 mfa_methods
                                           1─* mfa_recovery_codes
login_attempts (stand-alone, by email)
```

---

## 4. Delete behaviour (what disappears with what)

| You delete… | Also deleted (CASCADE) | Nulled (SET NULL) | Blocked (RESTRICT) |
|---|---|---|---|
| a tenant | roles, memberships, invitations, api_keys, refresh_tokens | audit_logs.tenant_id | — |
| a user | memberships, refresh/verify/reset tokens, MFA rows, api_keys they created, invitations they sent | audit_logs.user_id | — |
| a role | role_permissions, **invitations for that role** | — | memberships using it (`fk_membership_role_tenant`) |

⚠️ The application has **no endpoint that deletes tenants or users**. These rules matter for manual operations and future features.

---

## 5. Row-Level Security summary

| Table | RLS | Policy |
|---|---|---|
| roles, tenant_memberships, invitations, api_keys, audit_logs | ENABLE + **FORCE** | `tenant_isolation`: bypass = 'on' OR `tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid` (USING and WITH CHECK) |
| every other table | none | — |

Details and tests: [MULTI_TENANT_SECURITY.md](MULTI_TENANT_SECURITY.md).

---

## 6. Migration history

| Order | Revision | File | Contents |
|---|---|---|---|
| 1 | `03cd45c43c62` | [create_core_identity_tables](../backend/alembic/versions/03cd45c43c62_create_core_identity_tables.py) | permissions, tenants, users, roles, role_permissions, tenant_memberships |
| 2 | `d37814501f67` | [add_email_verification_tokens](../backend/alembic/versions/d37814501f67_add_email_verification_tokens.py) | email_verification_tokens |
| 3 | `4224ef76bd88` | [add_refresh_tokens](../backend/alembic/versions/4224ef76bd88_add_refresh_tokens.py) | refresh_tokens (+ indexes on family, tenant, user) |
| 4 | `75ffdcdd6f3e` | [add_security_mfa_api_keys_audit_logs_](../backend/alembic/versions/75ffdcdd6f3e_add_security_mfa_api_keys_audit_logs_.py) | login_attempts, api_keys, audit_logs, mfa_methods, mfa_recovery_codes, password_reset_tokens, invitations |
| 5 | `a7c3e9d2b4f1` | [session_metadata_and_rbac_backfill](../backend/alembic/versions/a7c3e9d2b4f1_session_metadata_and_rbac_backfill.py) | refresh_tokens.user_agent/ip_address, index `ix_refresh_tokens_user_active`, 17-permission seed, Admin = all, Member = 4 read permissions |
| 6 | `b8d4f0e3c5a2` | [row_level_security](../backend/alembic/versions/b8d4f0e3c5a2_row_level_security.py) | `saas_app` role, grants, `REVOKE` on alembic_version, default privileges, FORCE RLS + policies |

```bash
cd backend
alembic upgrade head      # apply
alembic history           # list
alembic current           # applied revision
alembic downgrade -1      # undo the last (RLS downgrade drops the policies, keeps the role)
```

Rules: never edit an applied migration; review `--autogenerate` output by hand; RLS policies, roles,
grants and seed data must be written manually.

---

## 7. Useful queries (run as an admin user, e.g. with `psql` against port 5433)

```sql
-- members of a tenant with their roles
SELECT u.email, r.name AS role, m.status
FROM tenant_memberships m JOIN users u ON u.id = m.user_id JOIN roles r ON r.id = m.role_id
JOIN tenants t ON t.id = m.tenant_id WHERE t.slug = 'acme-xxxxxxxx';

-- a user's refresh-token families (active sessions = revoked_at IS NULL)
SELECT family_id, count(*) AS rotations, max(created_at) AS last_refresh,
       bool_or(revoked_at IS NULL) AS active
FROM refresh_tokens WHERE user_id = '<uuid>' GROUP BY family_id;

-- recent security events
SELECT created_at, event_type, details FROM audit_logs ORDER BY created_at DESC LIMIT 50;

-- is RLS on?
SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class
WHERE relname IN ('roles','tenant_memberships','api_keys','invitations','audit_logs');
```
