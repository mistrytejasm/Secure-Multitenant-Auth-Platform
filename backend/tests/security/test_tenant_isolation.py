"""Authorization security tests (real DB).

Tenant A: Owner A (Admin), Admin A, Employee A      Tenant B: Owner B (Admin), Employee B
"""

import asyncio
import uuid

import pytest

from tests.helpers import API, add_member, create_role, login, role_id, signup


@pytest.fixture
async def world(client):
    owner_a = await signup(client, "owner-a")
    owner_b = await signup(client, "owner-b")
    await create_role(client, owner_a, "Employee", ["users:read", "memberships:read", "roles:read"])
    await create_role(client, owner_b, "Employee", ["users:read", "memberships:read", "roles:read"])
    admin_a = await add_member(client, owner_a, "admin-a", "Admin")
    emp_a = await add_member(client, owner_a, "emp-a", "Employee")
    emp_b = await add_member(client, owner_b, "emp-b", "Employee")
    members_b = (await client.get(f"{API}/memberships", headers=owner_b.h)).json()
    return {
        "owner_a": owner_a,
        "admin_a": admin_a,
        "emp_a": emp_a,
        "owner_b": owner_b,
        "emp_b": emp_b,
        "b_membership": next(m["id"] for m in members_b if m["email"] == emp_b.email),
        "b_employee_role": await role_id(client, owner_b, "Employee"),
        "b_admin_role": await role_id(client, owner_b, "Admin"),
    }


async def test_1_employee_a_cannot_read_tenant_b_users(client, world):
    members = (await client.get(f"{API}/memberships", headers=world["emp_a"].h)).json()
    emails = {m["email"] for m in members}
    assert world["emp_b"].email not in emails and world["owner_b"].email not in emails
    # forging the tenant claim is impossible (signature) - and a tampered token is rejected
    header, payload, sig = world["emp_a"].access.split(".")
    assert (
        await client.get(f"{API}/memberships", headers={"Authorization": f"Bearer {header}.{payload}.x{sig}"})
    ).status_code == 401


async def test_2_employee_a_cannot_update_tenant_b_users(client, world):
    r = await client.patch(
        f"{API}/memberships/{world['b_membership']}", headers=world["emp_a"].h, json={"status": "suspended"}
    )
    assert r.status_code == 403  # lacks permission in own tenant


async def test_3_employee_a_cannot_delete_tenant_b_resources(client, world):
    r = await client.delete(f"{API}/memberships/{world['b_membership']}", headers=world["emp_a"].h)
    assert r.status_code == 403
    r = await client.delete(f"{API}/roles/{world['b_employee_role']}", headers=world["emp_a"].h)
    assert r.status_code == 403


async def test_4_admin_a_cannot_modify_tenant_b_roles_or_members(client, world):
    h = world["admin_a"].h
    assert (
        await client.patch(f"{API}/roles/{world['b_employee_role']}", headers=h, json={"name": "pwn"})
    ).status_code == 404
    assert (await client.delete(f"{API}/roles/{world['b_employee_role']}", headers=h)).status_code == 404
    assert (
        await client.patch(
            f"{API}/memberships/{world['b_membership']}", headers=h, json={"status": "suspended"}
        )
    ).status_code == 404
    assert (await client.delete(f"{API}/memberships/{world['b_membership']}", headers=h)).status_code == 404
    roles_b = (await client.get(f"{API}/roles", headers=world["owner_b"].h)).json()
    assert "pwn" not in {r["name"] for r in roles_b}


async def test_5_tenant_a_cannot_assign_tenant_b_role(client, world):
    a_members = (await client.get(f"{API}/memberships", headers=world["owner_a"].h)).json()
    emp_a_mid = next(m["id"] for m in a_members if m["email"] == world["emp_a"].email)
    r = await client.patch(
        f"{API}/memberships/{emp_a_mid}", headers=world["owner_a"].h, json={"role_id": world["b_admin_role"]}
    )
    assert r.status_code == 404
    r = await client.post(
        f"{API}/invitations",
        headers=world["owner_a"].h,
        json={"email": "x@example.com", "role_id": world["b_admin_role"]},
    )
    assert r.status_code == 404


async def test_6_employee_cannot_self_escalate(client, world):
    emp = world["emp_a"]
    me = (await client.get(f"{API}/users/me", headers=emp.h)).json()
    admin_role = await role_id(client, world["owner_a"], "Admin")
    r = await client.patch(
        f"{API}/memberships/{me['membership_id']}", headers=emp.h, json={"role_id": admin_role}
    )
    assert r.status_code == 403
    r = await client.post(
        f"{API}/roles", headers=emp.h, json={"name": "Root", "permission_codes": ["roles:create"]}
    )
    assert r.status_code == 403


async def test_7_removed_member_loses_access(client, world):
    a_members = (await client.get(f"{API}/memberships", headers=world["owner_a"].h)).json()
    mid = next(m["id"] for m in a_members if m["email"] == world["emp_a"].email)
    assert (await client.delete(f"{API}/memberships/{mid}", headers=world["owner_a"].h)).status_code == 200
    assert (await client.get(f"{API}/memberships", headers=world["emp_a"].h)).status_code == 403
    assert (
        await client.post(f"{API}/auth/refresh", json={"refresh_token": world["emp_a"].refresh})
    ).status_code == 401


async def test_7b_suspended_member_loses_access_immediately(client, world):
    a_members = (await client.get(f"{API}/memberships", headers=world["owner_a"].h)).json()
    mid = next(m["id"] for m in a_members if m["email"] == world["emp_a"].email)
    r = await client.patch(
        f"{API}/memberships/{mid}", headers=world["owner_a"].h, json={"status": "suspended"}
    )
    assert r.status_code == 200
    assert (await client.get(f"{API}/memberships", headers=world["emp_a"].h)).status_code == 403


async def test_8_disabled_user_loses_access(client, world, db_exec):
    await db_exec("UPDATE users SET is_active=false WHERE email=:e", e=world["emp_a"].email)
    assert (await client.get(f"{API}/memberships", headers=world["emp_a"].h)).status_code == 401
    assert (
        await client.post(f"{API}/auth/refresh", json={"refresh_token": world["emp_a"].refresh})
    ).status_code == 401


async def test_9_disabled_tenant_loses_access(client, world, db_exec):
    await db_exec("UPDATE tenants SET is_active=false WHERE slug=:s", s=world["owner_b"].slug)
    assert (await client.get(f"{API}/memberships", headers=world["owner_b"].h)).status_code == 403
    assert (
        await client.post(f"{API}/auth/refresh", json={"refresh_token": world["owner_b"].refresh})
    ).status_code == 401
    await db_exec("UPDATE tenants SET is_active=true WHERE slug=:s", s=world["owner_b"].slug)


async def test_10_revoked_session_cannot_refresh(client, world):
    acct = world["owner_b"]
    await client.post(f"{API}/auth/logout", json={"refresh_token": acct.refresh})
    assert (await client.post(f"{API}/auth/refresh", json={"refresh_token": acct.refresh})).status_code == 401


async def test_11_old_refresh_token_triggers_replay_response(client, world, db_exec):
    acct = world["emp_b"]
    new = (await client.post(f"{API}/auth/refresh", json={"refresh_token": acct.refresh})).json()[
        "refresh_token"
    ]
    assert (await client.post(f"{API}/auth/refresh", json={"refresh_token": acct.refresh})).status_code == 401
    assert (await client.post(f"{API}/auth/refresh", json={"refresh_token": new})).status_code == 401
    from app.core.security import hash_token

    alive = await db_exec(
        "SELECT count(*) FROM refresh_tokens WHERE revoked_at IS NULL AND family_id = "
        "(SELECT family_id FROM refresh_tokens WHERE token_hash=:h)",
        h=hash_token(acct.refresh),
    )
    assert alive[0][0] == 0


async def test_12_request_tampering_cannot_bypass_authorization(client, world):
    emp = world["emp_a"]
    # unknown/extra body fields are rejected, so no hidden "tenant_id"/"is_admin" overrides
    r = await client.post(
        f"{API}/invitations",
        headers=world["owner_a"].h,
        json={"email": "y@example.com", "role_id": world["b_employee_role"], "tenant_id": str(uuid.uuid4())},
    )
    assert r.status_code == 422
    # random/guessed IDs get 404, never another tenant's data
    assert (await client.delete(f"{API}/roles/{uuid.uuid4()}", headers=world["owner_a"].h)).status_code == 404
    # privileged endpoints are blocked for the employee regardless of the client UI
    for method, path in [
        ("get", "/audit-logs"),
        ("get", "/api-keys"),
        ("get", "/invitations"),
        ("patch", "/tenants/current"),
    ]:
        resp = await getattr(client, method)(
            f"{API}{path}", headers=emp.h, **({"json": {"name": "x" * 5}} if method == "patch" else {})
        )
        assert resp.status_code == 403, path


async def test_invitation_token_reuse_and_wrong_recipient(client, world):
    from tests.helpers import last_email_token, register

    owner = world["owner_a"]
    invitee = await register(client, "invitee")
    stranger = await register(client, "stranger")
    rid = await role_id(client, owner, "Member")
    await client.post(f"{API}/invitations", headers=owner.h, json={"email": invitee, "role_id": rid})
    token = last_email_token(invitee, "invitation")
    stranger_h = {"Authorization": f"Bearer {(await login(client, stranger)).json()['access_token']}"}
    assert (
        await client.post(f"{API}/invitations/accept", headers=stranger_h, json={"token": token})
    ).status_code == 403
    invitee_h = {"Authorization": f"Bearer {(await login(client, invitee)).json()['access_token']}"}
    assert (
        await client.post(f"{API}/invitations/accept", headers=invitee_h, json={"token": token})
    ).status_code == 200
    assert (
        await client.post(f"{API}/invitations/accept", headers=invitee_h, json={"token": token})
    ).status_code == 400


async def test_privilege_escalation_guards(client, world):
    owner = world["owner_a"]
    # A "Manager" that can manage roles/members but not API keys or audit logs
    await create_role(
        client,
        owner,
        "Manager",
        [
            "roles:read",
            "roles:create",
            "roles:update",
            "memberships:read",
            "memberships:update",
            "memberships:invite",
        ],
    )
    mgr = await add_member(client, owner, "manager", "Manager")
    # cannot grant permissions it doesn't hold
    r = await client.post(
        f"{API}/roles", headers=mgr.h, json={"name": "Sneaky", "permission_codes": ["api_keys:create"]}
    )
    assert r.status_code == 403
    ok = await client.post(
        f"{API}/roles", headers=mgr.h, json={"name": "Reader", "permission_codes": ["roles:read"]}
    )
    assert ok.status_code == 201
    # cannot change its own role's permissions
    mgr_role = await role_id(client, owner, "Manager")
    r = await client.patch(
        f"{API}/roles/{mgr_role}", headers=mgr.h, json={"permission_codes": ["roles:read"]}
    )
    assert r.status_code == 403
    # cannot promote someone to Admin (Admin has permissions the manager lacks)
    a_members = (await client.get(f"{API}/memberships", headers=owner.h)).json()
    emp_mid = next(m["id"] for m in a_members if m["email"] == world["emp_a"].email)
    admin_role = await role_id(client, owner, "Admin")
    r = await client.patch(f"{API}/memberships/{emp_mid}", headers=mgr.h, json={"role_id": admin_role})
    assert r.status_code == 403
    # cannot suspend an Admin (target outranks the actor)
    admin_mid = next(m["id"] for m in a_members if m["email"] == world["admin_a"].email)
    r = await client.patch(f"{API}/memberships/{admin_mid}", headers=mgr.h, json={"status": "suspended"})
    assert r.status_code == 403
    # system roles are immutable
    r = await client.patch(f"{API}/roles/{admin_role}", headers=owner.h, json={"permission_codes": []})
    assert r.status_code == 400
    r = await client.delete(f"{API}/roles/{admin_role}", headers=owner.h)
    assert r.status_code == 400


async def test_last_admin_protection(client):
    owner = await signup(client, "solo")
    me = (await client.get(f"{API}/users/me", headers=owner.h)).json()
    # own membership can't be changed
    r = await client.patch(
        f"{API}/memberships/{me['membership_id']}", headers=owner.h, json={"status": "suspended"}
    )
    assert r.status_code == 403
    second = await add_member(client, owner, "second-admin", "Admin")
    members = (await client.get(f"{API}/memberships", headers=second.h)).json()
    owner_mid = next(m["id"] for m in members if m["email"] == owner.email)
    # second admin can demote the owner because another admin (itself) remains
    member_role = await role_id(client, owner, "Member")
    assert (
        await client.patch(f"{API}/memberships/{owner_mid}", headers=second.h, json={"role_id": member_role})
    ).status_code == 200
    # now the remaining admin can't be removed by anyone else - there is no one left with rights,
    # and the service guard refuses to leave the tenant without an active Admin:
    from app.db.session import AsyncSessionLocal, set_system_context
    from app.services import membership_service
    from app.services.rbac_service import ALL_PERMISSION_CODES

    second_mid = next(m["id"] for m in members if m["email"] == second.email)
    async with AsyncSessionLocal() as db:
        await set_system_context(db)
        tenant_id = uuid.UUID(me["tenant"]["id"])
        with pytest.raises(Exception) as exc:
            await membership_service.remove_membership(
                db,
                tenant_id=tenant_id,
                membership_id=uuid.UUID(second_mid),
                actor_membership_id=None,
                actor_permissions=ALL_PERMISSION_CODES,
            )
        assert "at least one active Admin" in str(exc.value)
        await db.rollback()


async def test_concurrent_cross_tenant_requests_do_not_leak(client, world):
    """Pooled connections must not carry tenant context between requests."""
    a, b = world["owner_a"], world["owner_b"]

    async def members(acct):
        return {m["email"] for m in (await client.get(f"{API}/memberships", headers=acct.h)).json()}

    results = await asyncio.gather(*[members(a if i % 2 else b) for i in range(20)])
    for i, emails in enumerate(results):
        if i % 2:
            assert b.email not in emails and a.email in emails
        else:
            assert a.email not in emails and b.email in emails
