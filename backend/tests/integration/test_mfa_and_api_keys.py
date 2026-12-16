import time

import pyotp

from app.core.config import settings
from tests.helpers import API, PASSWORD, add_member, login, signup


async def _enable_mfa(client, acct) -> tuple[str, list[str]]:
    setup = await client.post(f"{API}/mfa/setup", headers=acct.h)
    assert setup.status_code == 200
    body = setup.json()
    assert body["qr_code"].startswith("data:image/svg+xml;base64,")
    secret = body["secret"]
    bad = await client.post(f"{API}/mfa/verify-setup", headers=acct.h, json={"code": "000000"})
    assert bad.status_code == 400
    ok = await client.post(f"{API}/mfa/verify-setup", headers=acct.h, json={"code": pyotp.TOTP(secret).now()})
    assert ok.status_code == 200
    codes = ok.json()["recovery_codes"]
    assert len(codes) == 8
    return secret, codes


async def test_mfa_enrollment_and_login_challenge(client, db_exec, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_MFA_PER_USER", 50)  # this test makes many attempts
    acct = await signup(client, "mfa")
    secret, codes = await _enable_mfa(client, acct)
    stored = await db_exec(
        "SELECT encrypted_secret FROM mfa_methods m JOIN users u ON u.id=m.user_id WHERE u.email=:e",
        e=acct.email,
    )
    assert secret not in stored[0][0]  # encrypted at rest
    hashed = await db_exec(
        "SELECT code_hash FROM mfa_recovery_codes c JOIN users u ON u.id=c.user_id WHERE u.email=:e",
        e=acct.email,
    )
    assert codes[0] not in {h[0] for h in hashed}

    # password alone no longer yields tokens
    r = await login(client, acct.email)
    assert r.status_code == 200 and r.json()["status"] == "mfa_required" and "access_token" not in r.json()
    challenge = r.json()["mfa_token"]
    # the challenge token is not an access token
    assert (
        await client.get(f"{API}/users/me", headers={"Authorization": f"Bearer {challenge}"})
    ).status_code == 401
    bad = await client.post(f"{API}/auth/login/mfa", json={"mfa_token": challenge, "code": "123456"})
    assert bad.status_code == 401

    # the current code was just consumed by verify-setup (replay-protected); use the next step
    code = pyotp.TOTP(secret).at(time.time() + 30)
    ok = await client.post(f"{API}/auth/login/mfa", json={"mfa_token": challenge, "code": code})
    assert ok.status_code == 200 and ok.json()["access_token"]
    # challenge is single use, and the same TOTP code cannot be replayed
    challenge2 = (await login(client, acct.email)).json()["mfa_token"]
    replay = await client.post(f"{API}/auth/login/mfa", json={"mfa_token": challenge2, "code": code})
    assert replay.status_code == 401
    again = await client.post(f"{API}/auth/login/mfa", json={"mfa_token": challenge, "code": code})
    assert again.status_code == 401

    # recovery code works exactly once
    rc = await client.post(f"{API}/auth/login/mfa", json={"mfa_token": challenge2, "recovery_code": codes[0]})
    assert rc.status_code == 200
    challenge3 = (await login(client, acct.email)).json()["mfa_token"]
    reuse = await client.post(
        f"{API}/auth/login/mfa", json={"mfa_token": challenge3, "recovery_code": codes[0]}
    )
    assert reuse.status_code == 401
    status = await client.get(f"{API}/mfa/status", headers=acct.h)
    assert status.json() == {"enabled": True, "recovery_codes_remaining": 7}


async def test_mfa_disable_requires_password_and_factor(client):
    acct = await signup(client, "mfa-off")
    secret, codes = await _enable_mfa(client, acct)
    assert (await client.post(f"{API}/mfa/setup", headers=acct.h)).status_code == 400  # no silent re-enroll
    no_pw = await client.post(
        f"{API}/mfa/disable", headers=acct.h, json={"password": "Wrong-Passw0rd!", "code": codes[1][:8]}
    )
    assert no_pw.status_code in (401, 422)
    no_code = await client.post(
        f"{API}/mfa/disable", headers=acct.h, json={"password": PASSWORD, "code": "000000"}
    )
    assert no_code.status_code == 400
    ok = await client.post(
        f"{API}/mfa/disable", headers=acct.h, json={"password": PASSWORD, "recovery_code": codes[1]}
    )
    assert ok.status_code == 200
    assert (await login(client, acct.email)).json()["status"] == "authenticated"


async def test_api_key_lifecycle_scopes_and_revocation(client, db_exec):
    owner = await signup(client, "keys")
    r = await client.post(
        f"{API}/api-keys", headers=owner.h, json={"name": "ci", "scopes": ["memberships:read", "roles:read"]}
    )
    assert r.status_code == 201
    raw = r.json()["api_key"]
    prefix, secret = raw.split(".")
    stored = await db_exec("SELECT secret_hash FROM api_keys WHERE key_prefix=:p", p=prefix)
    assert stored[0][0] != secret and len(stored[0][0]) == 64
    assert "api_key" not in (await client.get(f"{API}/api-keys", headers=owner.h)).json()[0]

    k = {"X-API-Key": raw}
    assert (await client.get(f"{API}/memberships", headers=k)).status_code == 200
    assert (await client.get(f"{API}/audit-logs", headers=k)).status_code == 403  # outside scopes
    assert (await client.post(f"{API}/api-keys", headers=k, json={"name": "x"})).status_code == 403
    assert (await client.get(f"{API}/users/me", headers=k)).status_code == 403  # user-only endpoint
    used = await db_exec("SELECT last_used_at FROM api_keys WHERE key_prefix=:p", p=prefix)
    assert used[0][0] is not None

    assert (
        await client.get(f"{API}/memberships", headers={"X-API-Key": prefix + ".wrong"})
    ).status_code == 401
    key_id = r.json()["id"]
    assert (await client.delete(f"{API}/api-keys/{key_id}", headers=owner.h)).status_code == 200
    assert (await client.get(f"{API}/memberships", headers=k)).status_code == 401


async def test_api_key_cannot_exceed_creator_permissions(client):
    owner = await signup(client, "keys-esc")
    role = await client.post(
        f"{API}/roles",
        headers=owner.h,
        json={"name": "KeyMaker", "permission_codes": ["api_keys:create", "roles:read"]},
    )
    member = await add_member(client, owner, "keymaker", "KeyMaker")
    r = await client.post(
        f"{API}/api-keys", headers=member.h, json={"name": "esc", "scopes": ["roles:delete"]}
    )
    assert r.status_code == 403
    ok = await client.post(
        f"{API}/api-keys", headers=member.h, json={"name": "fine", "scopes": ["roles:read"]}
    )
    assert ok.status_code == 201 and role.status_code == 201


async def test_mfa_login_is_rate_limited(client):
    acct = await signup(client, "mfa-rl")
    await _enable_mfa(client, acct)
    challenge = (await login(client, acct.email)).json()["mfa_token"]
    codes = [
        (
            await client.post(f"{API}/auth/login/mfa", json={"mfa_token": challenge, "code": "000000"})
        ).status_code
        for _ in range(7)
    ]
    assert codes[:5] == [401] * 5 and 429 in codes[5:]
