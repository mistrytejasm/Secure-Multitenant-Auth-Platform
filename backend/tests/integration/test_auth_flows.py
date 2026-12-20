"""Registration, verification, login, refresh rotation, logout, sessions, passwords."""

import asyncio

from app.core.config import settings
from app.services import email_service
from app.services.rbac_service import PERMISSION_CATALOG
from tests.helpers import API, PASSWORD, last_email_token, login, register, signup


async def test_registration_creates_tenant_admin_and_hashed_token(client, db_exec):
    email = await register(client, "reg", "Reg Co", verify=False)
    rows = await db_exec(
        "SELECT u.password_hash, u.is_email_verified, r.name, r.is_system, t.slug "
        "FROM users u JOIN tenant_memberships m ON m.user_id=u.id JOIN roles r ON r.id=m.role_id "
        "JOIN tenants t ON t.id=m.tenant_id WHERE u.email=:e",
        e=email,
    )
    pw_hash, verified, role, is_system, slug = rows[0]
    assert pw_hash.startswith("$argon2id$") and not verified
    assert role == "Admin" and is_system and slug.startswith("reg-co-")
    raw = last_email_token(email, "verify_email")
    stored = await db_exec(
        "SELECT token_hash FROM email_verification_tokens t JOIN users u ON u.id=t.user_id WHERE u.email=:e",
        e=email,
    )
    assert stored[0][0] != raw and len(stored[0][0]) == 64  # only the hash is stored
    perms = await db_exec(
        "SELECT count(*) FROM role_permissions rp JOIN roles r ON r.id=rp.role_id JOIN tenant_memberships m "
        "ON m.role_id=r.id JOIN users u ON u.id=m.user_id WHERE u.email=:e",
        e=email,
    )
    assert perms[0][0] == len(PERMISSION_CATALOG)  # Admin holds the whole catalog


async def test_registration_validation_and_duplicates(client):
    r = await client.post(
        f"{API}/auth/register", json={"name": "R", "email": "bad", "password": "123", "company_name": "A"}
    )
    assert r.status_code == 422
    r = await client.post(
        f"{API}/auth/register",
        json={
            "name": "Ok",
            "email": "x@example.com",
            "password": PASSWORD,
            "company_name": "Co",
            "is_admin": True,
        },
    )
    assert r.status_code == 422  # unknown fields rejected (mass assignment)
    email = await register(client, "dup")
    r = await client.post(
        f"{API}/auth/register",
        json={"name": "Dup", "email": email.upper(), "password": PASSWORD, "company_name": "Dup2"},
    )
    # no account enumeration: identical response, the real owner is told by email instead
    assert r.status_code == 202
    fresh = await client.post(
        f"{API}/auth/register",
        json={
            "name": "New",
            "email": "brand-new@example.com",
            "password": PASSWORD,
            "company_name": "New Co",
        },
    )
    assert r.json() == fresh.json()
    assert email_service.outbox[-2].kind == "account_exists" and email_service.outbox[-2].to == email


async def test_email_verification_single_use_and_expiry(client, db_exec):
    email = await register(client, "ver", verify=False)
    assert (await login(client, email)).status_code == 403  # unverified
    token = last_email_token(email, "verify_email")
    assert (await client.post(f"{API}/auth/verify-email", json={"token": token})).status_code == 200
    assert (await client.post(f"{API}/auth/verify-email", json={"token": token})).status_code == 400

    email2 = await register(client, "exp", verify=False)
    token2 = last_email_token(email2, "verify_email")
    await db_exec(
        "UPDATE email_verification_tokens SET expires_at = now() - interval '1 minute' "
        "WHERE user_id=(SELECT id FROM users WHERE email=:e)",
        e=email2,
    )
    assert (await client.post(f"{API}/auth/verify-email", json={"token": token2})).status_code == 400


async def test_concurrent_verification_has_one_winner(client):
    email = await register(client, "race", verify=False)
    token = last_email_token(email, "verify_email")
    results = await asyncio.gather(
        *[client.post(f"{API}/auth/verify-email", json={"token": token}) for _ in range(5)]
    )
    assert sorted(r.status_code for r in results) == [200, 400, 400, 400, 400]


async def test_resend_verification_invalidates_old_link(client):
    email = await register(client, "resend", verify=False)
    old = last_email_token(email, "verify_email")
    r = await client.post(f"{API}/auth/resend-verification", json={"email": email})
    assert r.status_code == 202
    new = last_email_token(email, "verify_email")
    assert new != old
    assert (await client.post(f"{API}/auth/verify-email", json={"token": old})).status_code == 400
    assert (await client.post(f"{API}/auth/verify-email", json={"token": new})).status_code == 200
    # unknown email: same generic answer
    r2 = await client.post(f"{API}/auth/resend-verification", json={"email": "nobody@example.com"})
    assert r2.status_code == 202 and r2.json() == r.json()


async def test_login_failures_are_generic(client, db_exec):
    acct = await signup(client, "login")
    bad_pw = await login(client, acct.email, "Wrong-Password-123")
    unknown = await login(client, "ghost@example.com", "Wrong-Password-123")
    wrong_tenant = await login(client, acct.email, slug="not-my-tenant")
    assert bad_pw.status_code == unknown.status_code == wrong_tenant.status_code == 401
    assert bad_pw.json() == unknown.json() == wrong_tenant.json()

    await db_exec("UPDATE users SET is_active=false WHERE email=:e", e=acct.email)
    assert (await login(client, acct.email)).status_code == 401
    await db_exec("UPDATE users SET is_active=true WHERE email=:e", e=acct.email)

    await db_exec("UPDATE tenants SET is_active=false WHERE slug=:s", s=acct.slug)
    assert (await login(client, acct.email)).status_code == 401
    await db_exec("UPDATE tenants SET is_active=true WHERE slug=:s", s=acct.slug)

    attempts = await db_exec(
        "SELECT succeeded, failure_reason FROM login_attempts WHERE email=:e", e=acct.email
    )
    assert (False, "bad_password") in [tuple(a) for a in attempts]


async def test_login_rate_limited(client):
    acct = await signup(client, "brute")
    codes = [(await login(client, acct.email, "Wrong-Password-123")).status_code for _ in range(7)]
    assert codes[:5] == [401] * 5 and codes[5:] == [429, 429]
    # even the correct password is blocked while limited
    assert (await login(client, acct.email)).status_code == 429


async def test_refresh_rotation_replay_and_family_revocation(client, db_exec):
    acct = await signup(client, "rot")
    r1 = await client.post(f"{API}/auth/refresh", json={"refresh_token": acct.refresh})
    assert r1.status_code == 200
    new = r1.json()["refresh_token"]
    assert new != acct.refresh
    rows = await db_exec(
        "SELECT count(DISTINCT family_id), count(*) FROM refresh_tokens rt "
        "JOIN users u ON u.id=rt.user_id WHERE u.email=:e",
        e=acct.email,
    )
    assert rows[0] == (1, 2)  # same family, chained

    replay = await client.post(f"{API}/auth/refresh", json={"refresh_token": acct.refresh})
    assert replay.status_code == 401
    # replay revoked the whole family -> the legitimately rotated token is dead too
    assert (await client.post(f"{API}/auth/refresh", json={"refresh_token": new})).status_code == 401
    events = await db_exec(
        "SELECT event_type FROM audit_logs WHERE event_type='auth.refresh_token_reuse_detected'"
    )
    assert events


async def test_refresh_grace_window_does_not_kill_family(client, monkeypatch):
    monkeypatch.setattr(settings, "REFRESH_REUSE_GRACE_SECONDS", 30)
    acct = await signup(client, "grace")
    new = (await client.post(f"{API}/auth/refresh", json={"refresh_token": acct.refresh})).json()[
        "refresh_token"
    ]
    # a concurrent tab re-sends the old token within the grace window
    assert (await client.post(f"{API}/auth/refresh", json={"refresh_token": acct.refresh})).status_code == 401
    assert (await client.post(f"{API}/auth/refresh", json={"refresh_token": new})).status_code == 200


async def test_concurrent_refresh_yields_single_rotation(client, db_exec):
    acct = await signup(client, "concur")
    results = await asyncio.gather(
        *[client.post(f"{API}/auth/refresh", json={"refresh_token": acct.refresh}) for _ in range(4)]
    )
    assert [r.status_code for r in results].count(200) == 1


async def test_logout_revokes_refresh_and_access_token(client):
    acct = await signup(client, "logout")
    r = await client.post(f"{API}/auth/logout", headers=acct.h, json={"refresh_token": acct.refresh})
    assert r.status_code == 200
    assert (await client.post(f"{API}/auth/refresh", json={"refresh_token": acct.refresh})).status_code == 401
    assert (await client.get(f"{API}/users/me", headers=acct.h)).status_code == 401


async def test_logout_all_and_session_management(client):
    acct = await signup(client, "sessions")
    second = (await login(client, acct.email)).json()
    sessions = (await client.get(f"{API}/auth/sessions", headers=acct.h)).json()
    assert len(sessions) == 2
    # revoke one specific session
    target = sessions[0]["id"]
    assert (await client.delete(f"{API}/auth/sessions/{target}", headers=acct.h)).status_code == 200
    assert len((await client.get(f"{API}/auth/sessions", headers=acct.h)).json()) == 1

    await asyncio.sleep(1.1)  # access-token iat has 1s resolution
    r = await client.post(
        f"{API}/auth/logout-all", headers={"Authorization": f"Bearer {second['access_token']}"}
    )
    assert r.status_code == 200
    for token in (acct.access, second["access_token"]):
        assert (
            await client.get(f"{API}/users/me", headers={"Authorization": f"Bearer {token}"})
        ).status_code == 401
    for rt in (acct.refresh, second["refresh_token"]):
        assert (await client.post(f"{API}/auth/refresh", json={"refresh_token": rt})).status_code == 401


async def test_change_password_policy_and_revocation(client):
    acct = await signup(client, "chpw")
    other = (await login(client, acct.email)).json()
    new_pw = "An0ther-Str0ng-Passw0rd!"
    weak = await client.post(
        f"{API}/auth/change-password",
        headers=acct.h,
        json={"current_password": PASSWORD, "new_password": "weak"},
    )
    assert weak.status_code == 422
    same = await client.post(
        f"{API}/auth/change-password",
        headers=acct.h,
        json={"current_password": PASSWORD, "new_password": PASSWORD},
    )
    assert same.status_code == 400
    wrong = await client.post(
        f"{API}/auth/change-password",
        headers=acct.h,
        json={"current_password": "Not-The-Passw0rd!", "new_password": new_pw},
    )
    assert wrong.status_code == 401

    await asyncio.sleep(1.1)
    r = await client.post(
        f"{API}/auth/change-password",
        headers=acct.h,
        json={"current_password": PASSWORD, "new_password": new_pw},
    )
    assert r.status_code == 200 and r.json()["access_token"]
    assert (
        await client.post(f"{API}/auth/refresh", json={"refresh_token": other["refresh_token"]})
    ).status_code == 401
    assert (
        await client.get(f"{API}/users/me", headers={"Authorization": f"Bearer {other['access_token']}"})
    ).status_code == 401
    me = await client.get(f"{API}/users/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert me.status_code == 200  # caller stays signed in with the fresh session
    assert (await login(client, acct.email)).status_code == 401
    assert (await login(client, acct.email, new_pw)).status_code == 200


async def test_password_reset_flow(client):
    acct = await signup(client, "reset")
    r = await client.post(f"{API}/auth/forgot-password", json={"email": acct.email})
    r_unknown = await client.post(f"{API}/auth/forgot-password", json={"email": "nobody@example.com"})
    assert r.status_code == r_unknown.status_code == 202 and r.json() == r_unknown.json()

    first = last_email_token(acct.email, "password_reset")
    await client.post(f"{API}/auth/forgot-password", json={"email": acct.email})
    token = last_email_token(acct.email, "password_reset")
    new_pw = "Reset-Passw0rd-123!"
    # older link is invalidated by the newer request
    assert (
        await client.post(f"{API}/auth/reset-password", json={"token": first, "new_password": new_pw})
    ).status_code == 400
    assert (
        await client.post(f"{API}/auth/reset-password", json={"token": token, "new_password": "weakweak"})
    ).status_code == 422
    assert (
        await client.post(f"{API}/auth/reset-password", json={"token": token, "new_password": new_pw})
    ).status_code == 200
    assert (
        await client.post(f"{API}/auth/reset-password", json={"token": token, "new_password": new_pw + "x"})
    ).status_code == 400
    assert (await client.post(f"{API}/auth/refresh", json={"refresh_token": acct.refresh})).status_code == 401
    assert (await login(client, acct.email)).status_code == 401
    assert (await login(client, acct.email, new_pw)).status_code == 200


async def test_cookie_transport_and_csrf(client):
    acct = await signup(client, "cookie")
    r = await client.post(
        f"{API}/auth/login",
        headers={"X-Token-Transport": "cookie"},
        json={"email": acct.email, "password": PASSWORD},
    )
    assert r.status_code == 200
    body = r.json()
    assert "refresh_token" not in body  # never exposed to browser JS
    set_cookie = r.headers.get_list("set-cookie")
    refresh_cookie = next(c for c in set_cookie if c.startswith(f"{settings.REFRESH_COOKIE_NAME}="))
    assert (
        "HttpOnly" in refresh_cookie
        and "SameSite=strict" in refresh_cookie
        and "Path=/api/v1/auth" in refresh_cookie
    )
    csrf = client.cookies.get(settings.CSRF_COOKIE_NAME)

    no_csrf = await client.post(f"{API}/auth/refresh", headers={"X-Token-Transport": "cookie"})
    assert no_csrf.status_code == 403
    ok = await client.post(
        f"{API}/auth/refresh", headers={"X-Token-Transport": "cookie", "X-CSRF-Token": csrf}
    )
    assert ok.status_code == 200 and "refresh_token" not in ok.json()
    client.cookies.clear()


async def test_multi_tenant_login_requires_selection(client):
    owner = await signup(client, "multi-owner")
    from tests.helpers import add_member

    member = await add_member(client, owner, "multi-member", "Member")
    r = await login(client, member.email)
    assert r.status_code == 200 and r.json()["status"] == "tenant_selection_required"
    assert {t["slug"] for t in r.json()["tenants"]} >= {owner.slug}
    # switching organization from an existing session
    own = await login(client, member.email, slug=r.json()["tenants"][0]["slug"])
    target = next(t["slug"] for t in r.json()["tenants"] if t["slug"] != r.json()["tenants"][0]["slug"])
    sw = await client.post(
        f"{API}/auth/switch-tenant",
        headers={"Authorization": f"Bearer {own.json()['access_token']}"},
        json={"tenant_slug": target},
    )
    assert sw.status_code == 200
    me = await client.get(f"{API}/users/me", headers={"Authorization": f"Bearer {sw.json()['access_token']}"})
    assert me.json()["tenant"]["slug"] == target
