"""Live end-to-end verification against running servers (API via the Vite proxy) + Mailpit.

Usage: python e2e_live.py [BASE_URL] [MAILPIT_URL]
"""

import re
import sys
import time
import uuid

import httpx
import pyotp

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
MAILPIT = (sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8025").rstrip("/")
API = f"{BASE}/api/v1"
PW = "Corr3ct-Horse-Battery!"
RUN = uuid.uuid4().hex[:8]

results: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, info: str = "") -> bool:
    results.append((name, bool(cond), info))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  -- {info}" if info and not cond else ""))
    return bool(cond)


def email(tag: str) -> str:
    return f"e2e-{RUN}-{tag}@example.com"


def mail_token(to: str, kind: str, tries: int = 30) -> str:
    """Poll Mailpit for the newest message to `to` and pull the token for the given link path."""
    path = {"verify": "verify-email", "reset": "reset-password", "invite": "accept-invite"}[kind]
    for _ in range(tries):
        r = httpx.get(f"{MAILPIT}/api/v1/search", params={"query": f'to:"{to}"'})
        for msg in r.json().get("messages", []):
            body = httpx.get(f"{MAILPIT}/api/v1/message/{msg['ID']}").json()
            m = re.search(rf"/{path}\?token=([A-Za-z0-9_\-]+)", body.get("Text", "") + body.get("HTML", ""))
            if m:
                return m.group(1)
        time.sleep(0.3)
    raise AssertionError(f"no {kind} email for {to}")


def bearer(t: str) -> dict:
    return {"Authorization": f"Bearer {t}"}


c = httpx.Client(timeout=20)

# ------------------------------------------------------------- registration
owner = email("owner")
r = c.post(
    f"{API}/auth/register",
    json={"name": "Olivia Owner", "email": owner, "password": PW, "company_name": f"Acme {RUN}"},
)
check("register returns 202", r.status_code == 202, r.text)
r2 = c.post(
    f"{API}/auth/register",
    json={"name": "Olivia Owner", "email": owner, "password": PW, "company_name": "Other"},
)
check("duplicate register does not reveal existence (202)", r2.status_code == 202, r2.text)
check(
    "weak password rejected (422)",
    c.post(
        f"{API}/auth/register",
        json={"name": "W", "email": email("weak"), "password": "password", "company_name": "W"},
    ).status_code
    == 422,
)
check(
    "mass-assignment field rejected (422)",
    c.post(
        f"{API}/auth/register",
        json={
            "name": "Xx",
            "email": email("mass"),
            "password": PW,
            "company_name": "M",
            "is_superuser": True,
        },
    ).status_code
    == 422,
)

r = c.post(f"{API}/auth/login", json={"email": owner, "password": PW})
check("login blocked before email verification (403)", r.status_code == 403, r.text)
check(
    "wrong password on unverified account gives generic 401",
    c.post(f"{API}/auth/login", json={"email": owner, "password": "Wrong-Passw0rd!!"}).status_code == 401,
)

c.post(f"{API}/auth/resend-verification", json={"email": owner})
tok = mail_token(owner, "verify")
check("verification email delivered via SMTP (Mailpit)", bool(tok))
r = c.post(f"{API}/auth/verify-email", json={"token": tok})
check("verify email with token from email", r.status_code == 200, r.text)
check(
    "verification token is single-use",
    c.post(f"{API}/auth/verify-email", json={"token": tok}).status_code == 400,
)

# --------------------------------------------------------------- login
r = c.post(f"{API}/auth/login", json={"email": owner, "password": PW})
check("login after verification", r.status_code == 200 and r.json().get("status") == "authenticated", r.text)
tokens = r.json()
at, rt = tokens["access_token"], tokens["refresh_token"]
me = c.get(f"{API}/users/me", headers=bearer(at)).json()
check(
    "/users/me returns tenant, role and permissions",
    me["role"] == "Admin" and len(me["permissions"]) == 17,
    str(me)[:200],
)
check(
    "unknown email login is generic 401",
    c.post(f"{API}/auth/login", json={"email": email("nobody"), "password": PW}).status_code == 401,
)
check("no token -> 401", c.get(f"{API}/users/me").status_code == 401)
check("garbage token -> 401", c.get(f"{API}/users/me", headers=bearer("abc.def.ghi")).status_code == 401)

# ---------------------------------------------------- security headers
h = c.get(f"{API}/users/me", headers=bearer(at)).headers
check(
    "security headers on API responses",
    h.get("x-content-type-options") == "nosniff"
    and h.get("x-frame-options") == "DENY"
    and "no-store" in h.get("cache-control", ""),
)
check("request id header present", bool(h.get("x-request-id")))

# ------------------------------------------------------ refresh rotation
r = c.post(f"{API}/auth/refresh", json={"refresh_token": rt})
check("refresh rotates tokens", r.status_code == 200 and r.json()["refresh_token"] != rt, r.text)
rt2 = r.json()["refresh_token"]
time.sleep(6)  # beyond the 5s concurrency grace window
check(
    "old refresh token replay rejected",
    c.post(f"{API}/auth/refresh", json={"refresh_token": rt}).status_code == 401,
)
check(
    "replay revokes the whole token family",
    c.post(f"{API}/auth/refresh", json={"refresh_token": rt2}).status_code == 401,
)

# ------------------------------------------------------ browser cookie transport
bc = httpx.Client(timeout=20, headers={"X-Token-Transport": "cookie"})
r = bc.post(f"{API}/auth/login", json={"email": owner, "password": PW})
setc = r.headers.get_list("set-cookie")
rc = next((x for x in setc if x.startswith("refresh_token=")), "")
check("cookie mode: refresh token not in JSON body", "refresh_token" not in r.json())
check(
    "cookie mode: refresh cookie HttpOnly+SameSite=Strict+scoped path",
    "HttpOnly" in rc and "SameSite=strict" in rc and "Path=/api/v1/auth" in rc,
    rc,
)
check("cookie refresh without CSRF header rejected (403)", bc.post(f"{API}/auth/refresh").status_code == 403)
csrf = bc.cookies.get("csrf_token")
r = bc.post(f"{API}/auth/refresh", headers={"X-CSRF-Token": csrf})
check("cookie refresh with CSRF header works", r.status_code == 200 and r.json().get("access_token"), r.text)
r = bc.post(
    f"{API}/auth/logout",
    headers={"X-CSRF-Token": bc.cookies.get("csrf_token") or "", **bearer(r.json()["access_token"])},
)
check("cookie logout", r.status_code == 200)
check(
    "refresh after logout fails",
    bc.post(f"{API}/auth/refresh", headers={"X-CSRF-Token": csrf}).status_code in (401, 403),
)

# relogin owner
tokens = c.post(f"{API}/auth/login", json={"email": owner, "password": PW}).json()
at, rt = tokens["access_token"], tokens["refresh_token"]
H = bearer(at)

# ---------------------------------------------------------------- RBAC
roles = c.get(f"{API}/roles", headers=H).json()
check("default Admin and Member system roles exist", {r_["name"] for r_ in roles} >= {"Admin", "Member"})
admin_role = next(r_["id"] for r_ in roles if r_["name"] == "Admin")
check(
    "system role cannot be modified",
    c.patch(f"{API}/roles/{admin_role}", headers=H, json={"name": "Hacked"}).status_code in (400, 403),
)
r = c.post(
    f"{API}/roles",
    headers=H,
    json={"name": "Support", "permission_codes": ["memberships:read", "audit_logs:read"]},
)
check("create custom role", r.status_code == 201, r.text)
support_role = r.json()["id"]
check(
    "unknown permission code rejected",
    c.post(f"{API}/roles", headers=H, json={"name": "Bad", "permission_codes": ["root:all"]}).status_code
    == 400,
)

# --------------------------------------------------------- invitations
member = email("member")
c.post(
    f"{API}/auth/register",
    json={"name": "Mia Member", "email": member, "password": PW, "company_name": f"Mia Co {RUN}"},
)
c.post(f"{API}/auth/verify-email", json={"token": mail_token(member, "verify")})
r = c.post(f"{API}/invitations", headers=H, json={"email": member, "role_id": support_role})
check("invite member", r.status_code == 201 and "token" not in r.json(), r.text)
inv_token = mail_token(member, "invite")
check("invitation email delivered", bool(inv_token))
mt = c.post(f"{API}/auth/login", json={"email": member, "password": PW}).json()["access_token"]
stranger = email("stranger")
c.post(
    f"{API}/auth/register",
    json={"name": "Sam Stranger", "email": stranger, "password": PW, "company_name": f"S {RUN}"},
)
c.post(f"{API}/auth/verify-email", json={"token": mail_token(stranger, "verify")})
st = c.post(f"{API}/auth/login", json={"email": stranger, "password": PW}).json()["access_token"]
check(
    "invite cannot be accepted by another user",
    c.post(f"{API}/invitations/accept", headers=bearer(st), json={"token": inv_token}).status_code == 403,
)
r = c.post(f"{API}/invitations/accept", headers=bearer(mt), json={"token": inv_token})
check("invitee accepts invite", r.status_code == 200 and r.json().get("tenant_slug"), r.text)
acme_slug = r.json()["tenant_slug"]
check(
    "invite token single-use",
    c.post(f"{API}/invitations/accept", headers=bearer(mt), json={"token": inv_token}).status_code == 400,
)

r = c.post(f"{API}/auth/login", json={"email": member, "password": PW})
check(
    "multi-tenant user gets tenant selection",
    r.json().get("status") == "tenant_selection_required" and len(r.json()["tenants"]) == 2,
    r.text,
)
r = c.post(f"{API}/auth/login", json={"email": member, "password": PW, "tenant_slug": acme_slug})
mt_acme = r.json()["access_token"]
mh = bearer(mt_acme)
me_m = c.get(f"{API}/users/me", headers=mh).json()
check(
    "member in Acme has Support role",
    me_m["role"] == "Support" and set(me_m["permissions"]) == {"memberships:read", "audit_logs:read"},
)
check("Support can read members", c.get(f"{API}/memberships", headers=mh).status_code == 200)
check(
    "Support cannot create roles (403)",
    c.post(f"{API}/roles", headers=mh, json={"name": "X1", "permission_codes": []}).status_code == 403,
)
check(
    "Support cannot invite (403)",
    c.post(f"{API}/invitations", headers=mh, json={"email": email("x"), "role_id": admin_role}).status_code
    == 403,
)
check(
    "Support cannot create API keys (403)",
    c.post(f"{API}/api-keys", headers=mh, json={"name": "k1"}).status_code == 403,
)
check(
    "Support cannot change own role (403)",
    c.patch(
        f"{API}/memberships/{me_m['membership_id']}", headers=mh, json={"role_id": admin_role}
    ).status_code
    == 403,
)
audit = c.get(f"{API}/audit-logs", headers=H, params={"event_type": "authz.denied"}).json()
check("authorization denials are audited", audit["total"] >= 1)

# --------------------------------------------------------- tenant isolation
own_slug = me["tenant"]["slug"]
r = c.post(f"{API}/auth/switch-tenant", headers=bearer(st), json={"tenant_slug": own_slug})
check("stranger cannot switch into Acme (403/404)", r.status_code in (403, 404))
mem_st = c.get(f"{API}/memberships", headers=bearer(st)).json()
check("stranger sees only own tenant's members", all(m["email"] == stranger for m in mem_st))
check(
    "stranger cannot touch Acme role by id (404)",
    c.patch(f"{API}/roles/{support_role}", headers=bearer(st), json={"name": "pwn"}).status_code == 404,
)
check(
    "stranger cannot read Acme audit logs",
    all(
        a["user_email"] in (stranger, None)
        for a in c.get(f"{API}/audit-logs", headers=bearer(st)).json()["items"]
    ),
)

# --------------------------------------------------------- last-admin guard
my_mid = me["membership_id"]
check(
    "admin cannot demote themself",
    c.patch(f"{API}/memberships/{my_mid}", headers=H, json={"role_id": support_role}).status_code == 403,
)

# -------------------------------------------------------------- API keys
r = c.post(f"{API}/api-keys", headers=H, json={"name": "ci", "scopes": ["memberships:read"]})
check(
    "create API key (shown once)", r.status_code == 201 and r.json()["api_key"].startswith("ak_live_"), r.text
)
key, key_id = r.json()["api_key"], r.json()["id"]
check(
    "API keys list never shows the secret",
    all("api_key" not in k for k in c.get(f"{API}/api-keys", headers=H).json()),
)
check(
    "API key authenticates scoped endpoint",
    c.get(f"{API}/memberships", headers={"X-API-Key": key}).status_code == 200,
)
check("API key can't exceed its scopes", c.get(f"{API}/roles", headers={"X-API-Key": key}).status_code == 403)
check(
    "API key can't create API keys",
    c.post(f"{API}/api-keys", headers={"X-API-Key": key}, json={"name": "k2"}).status_code == 403,
)
check(
    "tampered API key rejected",
    c.get(f"{API}/memberships", headers={"X-API-Key": key[:-2] + "xx"}).status_code == 401,
)
c.delete(f"{API}/api-keys/{key_id}", headers=H)
check("revoked API key rejected", c.get(f"{API}/memberships", headers={"X-API-Key": key}).status_code == 401)

# ------------------------------------------------------------------- MFA
setup = c.post(f"{API}/mfa/setup", headers=H).json()
check("MFA setup returns QR code", setup["qr_code"].startswith("data:image/svg+xml"))
totp = pyotp.TOTP(setup["secret"])
check(
    "MFA wrong code rejected",
    c.post(f"{API}/mfa/verify-setup", headers=H, json={"code": "000000"}).status_code == 400,
)
r = c.post(f"{API}/mfa/verify-setup", headers=H, json={"code": totp.now()})
check(
    "MFA enabled with recovery codes", r.status_code == 200 and len(r.json()["recovery_codes"]) == 8, r.text
)
codes = r.json()["recovery_codes"]
r = c.post(f"{API}/auth/login", json={"email": owner, "password": PW})
check("login now requires MFA", r.json().get("status") == "mfa_required" and "access_token" not in r.json())
ch = r.json()["mfa_token"]
check(
    "MFA challenge token is not an access token",
    c.get(f"{API}/users/me", headers=bearer(ch)).status_code == 401,
)
r = c.post(f"{API}/auth/login/mfa", json={"mfa_token": ch, "code": totp.at(time.time() + 30)})
check("MFA login with TOTP", r.status_code == 200 and r.json().get("access_token"), r.text)
check(
    "MFA challenge is single-use",
    c.post(f"{API}/auth/login/mfa", json={"mfa_token": ch, "code": totp.now()}).status_code == 401,
)
ch2 = c.post(f"{API}/auth/login", json={"email": owner, "password": PW}).json()["mfa_token"]
r = c.post(f"{API}/auth/login/mfa", json={"mfa_token": ch2, "recovery_code": codes[0]})
check("MFA login with recovery code", r.status_code == 200, r.text)
ch3 = c.post(f"{API}/auth/login", json={"email": owner, "password": PW}).json()["mfa_token"]
check(
    "recovery code single-use",
    c.post(f"{API}/auth/login/mfa", json={"mfa_token": ch3, "recovery_code": codes[0]}).status_code == 401,
)
r = c.post(f"{API}/mfa/disable", headers=H, json={"password": PW, "recovery_code": codes[1]})
check("disable MFA requires password + factor", r.status_code == 200, r.text)

# --------------------------------------------------------------- sessions
sessions = c.get(f"{API}/auth/sessions", headers=H).json()
check("sessions list", isinstance(sessions, list) and len(sessions) >= 2)
other = next(s for s in sessions if not s["current"])
check("revoke another session", c.delete(f"{API}/auth/sessions/{other['id']}", headers=H).status_code == 200)

# --------------------------------------------------------- password reset
r = c.post(f"{API}/auth/forgot-password", json={"email": owner})
check("forgot password 202", r.status_code == 202)
check(
    "forgot password for unknown email is identical (no enumeration)",
    c.post(f"{API}/auth/forgot-password", json={"email": email("ghost")}).json() == r.json(),
)
rtok = mail_token(owner, "reset")
new_pw = "N3w-Sup3r-Secret-Pass!"
r = c.post(f"{API}/auth/reset-password", json={"token": rtok, "new_password": new_pw})
check("reset password via emailed token", r.status_code == 200, r.text)
check(
    "reset token single-use",
    c.post(
        f"{API}/auth/reset-password", json={"token": rtok, "new_password": "An0ther-Passw0rd!!"}
    ).status_code
    == 400,
)
time.sleep(1.1)
check("reset revoked existing access tokens", c.get(f"{API}/users/me", headers=H).status_code == 401)
check(
    "old password no longer works",
    c.post(f"{API}/auth/login", json={"email": owner, "password": PW}).status_code == 401,
)
r = c.post(f"{API}/auth/login", json={"email": owner, "password": new_pw})
check("new password works", r.status_code == 200, r.text)
H = bearer(r.json()["access_token"])

# ------------------------------------------------------------- logout-all
time.sleep(1.1)
r = c.post(f"{API}/auth/logout-all", headers=H)
check("logout-all", r.status_code == 200)
check("access token dead after logout-all", c.get(f"{API}/users/me", headers=H).status_code == 401)

# --------------------------------------------------------------- rate limit
victim = email("ratelimit")
codes_seen = [
    c.post(f"{API}/auth/login", json={"email": victim, "password": "Wrong-Passw0rd!!"}).status_code
    for _ in range(7)
]
check("login brute force rate-limited (429)", 429 in codes_seen, str(codes_seen))

# ----------------------------------------------------------------- report
passed = sum(1 for _, ok, _ in results if ok)
print(f"\n{passed}/{len(results)} checks passed")
sys.exit(0 if passed == len(results) else 1)
