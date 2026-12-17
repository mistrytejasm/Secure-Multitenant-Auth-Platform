# Authorization and RBAC

Companion to Chapters [16–18](COMPLETE_PROJECT_LEARNING_GUIDE.md#chapter-16--authentication-vs-authorization) of the learning guide.
Sources: [api/deps.py](../backend/app/api/deps.py), [services/rbac_service.py](../backend/app/services/rbac_service.py),
[services/membership_service.py](../backend/app/services/membership_service.py), [services/api_key_service.py](../backend/app/services/api_key_service.py).

---

## 1. The model in one picture

```
user ──(membership: tenant, status)──► role (per tenant) ──► {permission codes}
                                                                   ▲
API key ──(tenant, creator)───── scopes ∩ creator's role permissions ┘

request ─► AuthContext{tenant, user?, api_key?, membership?, role?, permissions}
        ─► require_permission(code…) ─► service guards ─► tenant-scoped query (+ RLS)
```

Principles:
1. **Permissions, not role names**, are checked.
2. **Effective permissions are read from the DB** on every request, for the tenant in the token.
3. **Nobody can grant what they don't hold.**
4. **Tenant boundaries are enforced in queries and in the database.**

---

## 2. Permission catalogue (17 codes)

From [rbac_service.PERMISSION_CATALOG](../backend/app/services/rbac_service.py#L16-L34):

| Code | Description (from code) | Checked by an endpoint? | Admin | Member |
|---|---|---|---|---|
| `users:read` | View users in tenant | ⚠️ no | ✅ | ✅ |
| `users:create` | Create users in tenant | ⚠️ no | ✅ | |
| `users:update` | Update users in tenant | ⚠️ no | ✅ | |
| `users:delete` | Delete users in tenant | ⚠️ no | ✅ | |
| `roles:read` | View roles | ✅ | ✅ | ✅ |
| `roles:create` | Create custom roles | ✅ | ✅ | |
| `roles:update` | Update roles and permissions | ✅ | ✅ | |
| `roles:delete` | Delete custom roles | ✅ | ✅ | |
| `memberships:read` | View tenant members | ✅ | ✅ | ✅ |
| `memberships:invite` | Invite new members | ✅ | ✅ | |
| `memberships:update` | Update member roles or status | ✅ | ✅ | |
| `memberships:remove` | Remove members from tenant | ✅ | ✅ | |
| `settings:read` | View tenant settings | ✅ | ✅ | ✅ |
| `settings:update` | Update tenant settings | ✅ | ✅ | |
| `audit_logs:read` | View tenant audit logs | ✅ | ✅ | |
| `api_keys:create` | Create API keys | ✅ | ✅ | |
| `api_keys:revoke` | Revoke API keys | ✅ | ✅ | |

⚠️ The four `users:*` codes exist and can be granted, but no route requires them. Users join through
invitations; member management uses `memberships:*`.

---

## 3. Endpoint → requirement matrix

| Endpoint | Requirement | API key allowed? |
|---|---|---|
| `GET /permissions`, `GET /roles` | `roles:read` | ✅ |
| `POST /roles` | `roles:create` | ✅ |
| `PATCH /roles/{id}` | `roles:update` | ✅ (but see the note on `actor_role_id`) |
| `DELETE /roles/{id}` | `roles:delete` | ✅ |
| `GET /memberships` | `memberships:read` | ✅ |
| `PATCH /memberships/{id}` | `memberships:update` | ✅ |
| `DELETE /memberships/{id}` | `memberships:remove` | ✅ |
| `GET/POST /invitations`, `DELETE /invitations/{id}` | `memberships:invite` | ✅ |
| `POST /invitations/accept` | user token | ❌ |
| `GET /api-keys` | `api_keys:create` | ✅ |
| `POST /api-keys` | `api_keys:create` + user session | ❌ |
| `DELETE /api-keys/{id}` | `api_keys:revoke` | ✅ |
| `GET /tenants/current` | `settings:read` | ✅ |
| `PATCH /tenants/current` | `settings:update` | ✅ |
| `GET /audit-logs` | `audit_logs:read` | ✅ |
| `GET/PATCH /users/me`, `POST /auth/change-password` | user session (`get_user_context`) | ❌ |
| `/mfa/*`, `/auth/sessions*`, `/auth/logout-all`, `/auth/switch-tenant` | user token (`get_current_user`, no tenant check) | ❌ |

Note: when an API key calls `PATCH /roles/{id}` or a membership endpoint, `ctx.role` and
`ctx.membership` are `None`, so the "own role" and "own membership" guards don't apply. The key's
permissions are still capped by `validate_grant`.

---

## 4. Dependency ladder

| Dependency | Rejects with | Returns |
|---|---|---|
| `get_token_payload` | 401 missing, invalid or revoked token | claims |
| `get_current_user` | 401 inactive or unverified | `User` |
| `get_auth_context` | 401 bad API key / token; 403 no active membership or inactive tenant | `AuthContext` |
| `get_user_context` | 403 "This endpoint requires a user session." for API keys | `AuthContext` |
| `require_permission(*codes)` | 403 "Missing required permission: …" + audit `authz.denied` | `AuthContext` |
| `require_role(*names)` | 403 "Insufficient role." | ⚠️ defined, **unused** |

---

## 5. Guard catalogue (service level)

| Guard | Code | Error | Test |
|---|---|---|---|
| Unknown permission codes | `validate_grant` | 400 "Unknown permissions: …" | — |
| Grant beyond your own permissions | `validate_grant` | 403 "You cannot grant permissions you do not hold: …" | `test_privilege_escalation_guards` |
| Edit your own role's permissions | `update_role` | 403 "You cannot change the permissions of your own role." | same |
| Edit a role that holds permissions you lack | `update_role` (second `validate_grant`) | 403 | — |
| Rename or re-permission a system role | `update_role` | 400 "System roles cannot be renamed or have their permissions changed." | same |
| Delete a system role | `delete_role` | 400 "System roles cannot be deleted." | same |
| Delete a role in use | `delete_role` | 409 "Role is assigned to members. Reassign them before deleting it." | — |
| Duplicate role name (case-insensitive) | `create_role` | 409 | — |
| Change or remove your own membership | `_guard_target` | 403 "You cannot change or remove your own membership." | `test_last_admin_protection` |
| Manage a member who outranks you | `_guard_target` | 403 | `test_privilege_escalation_guards` |
| Assign a role you couldn't grant | `update_membership` | 403 | `test_6_employee_cannot_self_escalate` |
| Leave the tenant without an active Admin | `_ensure_other_admin_exists` | 409 "The organization must keep at least one active Admin." | `test_last_admin_protection` |
| Another tenant's role/membership/key/invite | tenant-filtered lookups | 404 | `test_4_…`, `test_5_…` |
| Invite an existing member | `invite` | 409 | — |
| Accept someone else's invitation | `accept_invitation` | 403 | `test_invitation_token_reuse_and_wrong_recipient` |
| API key scopes beyond the creator's | `create_key` → `validate_grant` | 403 | `test_api_key_cannot_exceed_creator_permissions` |

"Admin" for the last-Admin rule means a membership whose role is the **system** role named `Admin` with status `active`.

---

## 6. Decision walk-through

**"Can Manager M promote Employee E to Admin?"** (Manager = roles:read/create/update, memberships:read/update/invite)

```
PATCH /memberships/{E} {role_id: Admin}
1. require_permission("memberships:update")       M has it                       ✓
2. _get_membership(tenant, E)                     found in M's tenant            ✓
3. _guard_target: E ≠ M                                                          ✓
                  validate_grant(E's current role perms ⊆ M's perms)              ✓ (Employee is small)
4. get_tenant_role(tenant, Admin)                 found                          ✓
5. validate_grant(Admin perms ⊆ M's perms)        Admin has 17, M has 6           ✗ → 403
```

---

## 7. Audit trail of authorization changes

`role.created` (name, permissions), `role.updated` (field names only), `role.deleted`,
`membership.updated` (membership ID + changed fields), `membership.removed`, `membership.invited`
(email, role ID), `membership.invitation_revoked`, `membership.accepted`, `api_key.created` (prefix,
scopes), `api_key.revoked`, `tenant.updated`, and `authz.denied` (missing codes, path, method).
Visible in the UI's Audit log page with `audit_logs:read`.

---

## 8. Extending RBAC safely

1. Add the code to `PERMISSION_CATALOG` **and** a migration that inserts it (and grants it to existing Admin roles).
2. Protect the endpoint with `Depends(require_permission("new:code"))`.
3. If the endpoint changes someone else's access, call `validate_grant` in the service.
4. Look objects up with both `id` and `ctx.tenant.id`.
5. Add the UI gate (`NAV` permission, `RequirePermission`, `<Can>`). This is UX only.
6. Add a security test: an actor without the code gets 403; an actor from another tenant gets 404.

## 9. Limits

- Flat permissions: no hierarchy, wildcards or per-resource ACLs.
- No attribute-based rules (the `department` column is unused).
- No permission caching (correct but query-heavy).
