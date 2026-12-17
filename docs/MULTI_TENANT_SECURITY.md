# Multi-Tenant Security

Companion to [Chapter 19](COMPLETE_PROJECT_LEARNING_GUIDE.md#chapter-19--multi-tenant-isolation) of the learning guide.
Sources: [db/session.py](../backend/app/db/session.py), [RLS migration](../backend/alembic/versions/b8d4f0e3c5a2_row_level_security.py),
[tests/security/](../backend/tests/security).

---

## 1. Tenancy model

- **Shared database, shared schema**, with a `tenant_id` column on tenant-owned tables.
- **Users are global**: one account can belong to several tenants through `tenant_memberships`.
- **A session is bound to one tenant**: the access token's `tid` claim. Switching tenant issues a new session.

```
                 ┌─────────── users (global) ───────────┐
                 │ alice                 bob             │
                 └───┬───────────────────┬──────┬───────┘
          membership │ Admin             │Admin │ Support
                 ┌───▼──────┐       ┌────▼───┐ ┌▼─────────┐
                 │ Acme      │       │Bob's org│ │ Acme      │
                 └──────────┘       └────────┘ └──────────┘
```

---

## 2. The isolation layers

| # | Layer | Mechanism | What it stops |
|---|---|---|---|
| 1 | Identity → tenant binding | `tid` in a signed JWT; API keys carry their tenant | Choosing the tenant via a header or body |
| 2 | Membership check | `get_auth_context` requires an active membership in an active tenant | Access after removal, suspension or tenant disablement |
| 3 | Query scoping | Services filter by `ctx.tenant.id`, e.g. `get_tenant_role`, `_get_membership` | BOLA/IDOR (another tenant's ID → 404) |
| 4 | Schema constraint | Composite FK `(role_id, tenant_id) → roles(id, tenant_id)` | Assigning another tenant's role, even via a bug |
| 5 | **Row-Level Security** | FORCE RLS + `tenant_isolation` policy + NOBYPASSRLS role | A forgotten filter or a raw SQL bug |
| 6 | Input hardening | `extra="forbid"`, UUID path params | Injecting `tenant_id` into bodies; malformed IDs |
| 7 | UI hygiene | `queryClient.clear()` on every new token | Showing a previous tenant's cached data |

---

## 3. Row-Level Security in depth

### 3.1 The role

```sql
CREATE ROLE saas_app NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
GRANT USAGE ON SCHEMA public TO saas_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO saas_app;
REVOKE ALL ON alembic_version FROM saas_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO saas_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO saas_app;
-- and GRANT saas_app TO <migration user> so it can SET ROLE
```

Each new pooled connection runs `SET ROLE "saas_app"` if the role exists ([session.py `_set_app_role`](../backend/app/db/session.py#L48-L58)).
`DB_APP_ROLE` is validated as a simple identifier before it's interpolated.

### 3.2 The policy (applied to 5 tables)

```sql
ALTER TABLE <t> ENABLE ROW LEVEL SECURITY;
ALTER TABLE <t> FORCE  ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON <t>
  USING      (current_setting('app.rls_bypass', true) = 'on'
              OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
  WITH CHECK (same expression);
```

Tables: `roles`, `tenant_memberships`, `api_keys`, `invitations`, `audit_logs`.

| Piece | Purpose |
|---|---|
| `ENABLE` | Turns policies on for normal roles |
| `FORCE` | Also applies them to the table owner |
| `USING` | Visibility for SELECT/UPDATE/DELETE |
| `WITH CHECK` | New and updated rows must satisfy it (stops writing into another tenant) |
| `current_setting(x, true)` | Returns NULL instead of erroring when unset |
| `NULLIF(…, '')::uuid` | Empty → NULL → the comparison is never true → **fail closed** |

### 3.3 Setting the context: transaction-local and pool-safe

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

- The third argument `true` = `is_local`: the value disappears at COMMIT/ROLLBACK.
- The hook runs at the start of **every** transaction in the session, so the context survives
  multiple commits within a request and never outlives it.
- The values are passed as **bind parameters**, never string-formatted.

### 3.4 Context modes and every bypass call site

| Mode | API | Effect |
|---|---|---|
| Default | — | tenant `''`, bypass `off` → no tenant rows visible |
| Tenant | `set_tenant_context(db, tid)` | Only `tid`'s rows; also **switches the bypass off** |
| System | `set_system_context(db)` | bypass `on`: all rows |

Every `set_system_context` call in the code (review these when changing them):

| Where | Why it needs cross-tenant access |
|---|---|
| `auth_service.register_user` | Creating roles and memberships for a tenant that doesn't exist yet |
| `auth_service._active_memberships` (login, MFA, switch tenant, change password, `/users/me` org list) | Listing *the caller's own* memberships across tenants |
| `auth_service.refresh_session` | The refresh request has no tenant yet; joins memberships |
| `api_key_service.authenticate` | Finding a key by prefix before its tenant is known; **switches to tenant context right after** |
| `membership_service.accept_invitation` | Finding the invitation by token hash; **switches to the invitation's tenant right after** |
| `audit_service.record_audit_event` | A single flush when the event's tenant differs from the current context (e.g. `tenant_id=NULL`); switched back off afterwards |

Each of these queries filters by something the caller proved (user ID, token hash or key prefix),
so the bypass never exposes arbitrary tenants' data to the caller.

---

## 4. BOLA / IDOR defences per resource

| Resource | Lookup | Foreign ID result |
|---|---|---|
| Role | `get_tenant_role`: `id = :id AND tenant_id = :tid` | 404 "Role not found." |
| Membership | `_get_membership`: same pattern | 404 "Membership not found." |
| Invitation | `revoke_invitation`: same pattern | 404 "Invitation not found." |
| API key | `revoke_key`: same pattern | 404 "API key not found." |
| Session | `revoke_session`: `user_id = :me AND family_id = :id` | 404 "Session not found." |
| Audit logs | listing filtered by `tenant_id = ctx.tenant.id` | only your tenant |

Plus random UUIDv4 identifiers, so guessing is impractical.

---

## 5. Evidence: the tests

### Database-level ([test_rls.py](../backend/tests/security/test_rls.py))

| Test | Assertion |
|---|---|
| `test_rls_enabled_and_forced` | `relrowsecurity` and `relforcerowsecurity` are true on all 5 tables |
| `test_app_role_cannot_bypass_rls` | `rolsuper`, `rolbypassrls`, `rolcanlogin` are all false |
| `test_direct_sql_sees_only_current_tenant` | Context A sees only A, even with `WHERE tenant_id = B` |
| `test_no_context_fails_closed` | `count(*) = 0` on every tenant table |
| `test_cross_tenant_write_blocked` | UPDATE of B's rows = 0 rows; INSERT for B raises an RLS error |
| `test_context_does_not_leak_across_transactions` | Same connection, next transaction → 0 rows |
| `test_application_connections_run_as_app_role` | `current_user = saas_app` |

### API-level ([test_tenant_isolation.py](../backend/tests/security/test_tenant_isolation.py))

Twelve numbered attack tests plus invitation misuse, escalation guards, last-Admin protection and
`test_concurrent_cross_tenant_requests_do_not_leak` (20 interleaved concurrent requests from two
tenants; each sees only its own members).

---

## 6. What is NOT covered by RLS (and why that's acceptable)

| Table | Why there's no RLS | How it's protected |
|---|---|---|
| `users`, `tenants`, `permissions` | Global by design | Never listed wholesale; looked up by ID from the token, or by email in auth flows |
| `role_permissions` | No `tenant_id` | Reached only through a role the caller can see |
| `refresh_tokens`, verification/reset tokens | User-scoped secrets | Looked up by token hash or `user_id` from the token |
| `mfa_methods`, `mfa_recovery_codes` | User-scoped | Looked up by the authenticated user's ID |
| `login_attempts` | Security telemetry | Never exposed by the API |

⚠️ Because `users` isn't RLS-protected, a SQL-injection bug could still read the user table. All
ORM queries use bound parameters. The few raw `text()` statements (in `db/session.py`,
`services/audit_service.py` and the health check) use bind parameters or fixed literals, and the
`SET ROLE` statement only interpolates the validated `DB_APP_ROLE` identifier.

---

## 7. Checklist for adding a new tenant-owned table

1. Add a `tenant_id` column with an FK → `tenants` and an index.
2. In a migration: `ENABLE` + `FORCE` RLS and create the `tenant_isolation` policy with the same expression.
3. Make sure `saas_app` has privileges (default privileges cover new tables created by the migration user).
4. In services, always filter by `ctx.tenant.id`, and return 404 for misses.
5. If an auth flow must read it across tenants, use `set_system_context` and switch back to the tenant context as soon as possible.
6. Extend `TENANT_TABLES` in `test_rls.py` and add an API-level cross-tenant test.

---

## 8. Production notes

- Connect as a **non-superuser** role. Superusers bypass RLS even with FORCE. Relying on `SET ROLE` is a development convenience.
- With PgBouncer in transaction mode, the transaction-local settings work, but the session-level
  `SET ROLE` on connect isn't reliable. Connect directly as the app role in that setup (not verified in this repo).
- Monitor `authz.denied` and 404 bursts on resource endpoints; they can indicate ID probing.
