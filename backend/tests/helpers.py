import uuid
from dataclasses import dataclass

import httpx

from app.services import email_service

API = "/api/v1"
PASSWORD = "Sup3r-Secure-Passw0rd!"


@dataclass
class Account:
    email: str
    password: str
    slug: str
    access: str
    refresh: str

    @property
    def h(self) -> dict:
        return {"Authorization": f"Bearer {self.access}"}


def unique_email(tag: str) -> str:
    return f"{tag}-{uuid.uuid4().hex[:8]}@example.com"


def last_email_token(to: str, kind: str) -> str:
    for mail in reversed(email_service.outbox):
        if mail.to == to and mail.kind == kind:
            return mail.token
    raise AssertionError(f"No {kind} email sent to {to}")


async def register(
    client: httpx.AsyncClient, tag: str, company: str | None = None, verify: bool = True
) -> str:
    email = unique_email(tag)
    r = await client.post(
        f"{API}/auth/register",
        json={
            "name": f"User {tag}",
            "email": email,
            "password": PASSWORD,
            "company_name": company or f"{tag} Inc",
        },
    )
    assert r.status_code == 202, r.text
    if verify:
        r = await client.post(
            f"{API}/auth/verify-email", json={"token": last_email_token(email, "verify_email")}
        )
        assert r.status_code == 200, r.text
    return email


async def login(client, email: str, password: str = PASSWORD, slug: str | None = None) -> httpx.Response:
    body = {"email": email, "password": password}
    if slug:
        body["tenant_slug"] = slug
    return await client.post(f"{API}/auth/login", json=body)


async def signup(client, tag: str) -> Account:
    """Register + verify + login: returns the owner (Admin) of a fresh tenant."""
    email = await register(client, tag)
    r = await login(client, email)
    assert r.status_code == 200 and r.json()["status"] == "authenticated", r.text
    me = await client.get(f"{API}/users/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    return Account(
        email, PASSWORD, me.json()["tenant"]["slug"], r.json()["access_token"], r.json()["refresh_token"]
    )


async def role_id(client, owner: Account, name: str) -> str:
    roles = (await client.get(f"{API}/roles", headers=owner.h)).json()
    return next(r["id"] for r in roles if r["name"] == name)


async def add_member(client, owner: Account, tag: str, role_name: str) -> Account:
    """Invite a brand-new user into ``owner``'s tenant with ``role_name`` and log them into it."""
    email = await register(client, tag)  # they get their own tenant too
    rid = await role_id(client, owner, role_name)
    r = await client.post(f"{API}/invitations", headers=owner.h, json={"email": email, "role_id": rid})
    assert r.status_code == 201, r.text
    token = last_email_token(email, "invitation")
    own = (await login(client, email)).json()  # single own tenant -> authenticated
    r = await client.post(
        f"{API}/invitations/accept",
        headers={"Authorization": f"Bearer {own['access_token']}"},
        json={"token": token},
    )
    assert r.status_code == 200, r.text
    r = await login(client, email, slug=owner.slug)
    assert r.status_code == 200, r.text
    return Account(email, PASSWORD, owner.slug, r.json()["access_token"], r.json()["refresh_token"])


async def create_role(client, owner: Account, name: str, perms: list[str]) -> str:
    r = await client.post(f"{API}/roles", headers=owner.h, json={"name": name, "permission_codes": perms})
    assert r.status_code == 201, r.text
    return r.json()["id"]
