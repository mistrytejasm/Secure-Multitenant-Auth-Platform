# Interview Preparation

Companion to Part 8 ([Chapters 31–32](COMPLETE_PROJECT_LEARNING_GUIDE.md#chapter-31--explaining-the-project-2--5--10-minutes)) of the learning guide,
which contains the 2/5/10-minute scripts and 125 Q&A. This file adds **stories, drills and a self-check**.

> **Honesty rules.** Talk about what this repository demonstrates. Don't invent users, traffic,
> uptime, team size, deadlines or employers. "This project implements…" and "I'd add…" are strong
> answers; claiming things the code doesn't do is the fastest way to fail a deep-dive.

---

## 1. One-liners to memorise

| Topic | Line |
|---|---|
| The project | "A multi-tenant auth platform: Argon2id, TOTP MFA, rotating refresh tokens with theft detection, DB-backed RBAC, and tenant isolation enforced by Postgres RLS." |
| Sessions | "15-minute JWTs in memory, 7-day opaque refresh tokens in HttpOnly cookies, rotated on every use." |
| Theft detection | "Replaying a consumed refresh token revokes the whole family." |
| AuthZ | "Permissions come from the database on every request, never from the token." |
| Isolation | "Two walls: tenant-filtered queries and forced Row-Level Security with transaction-local context." |
| Honesty | "SSO, passkeys and key rotation aren't implemented. Here's how I'd add them." |

---

## 2. STAR stories grounded in the repository

These are based on fixes recorded in [FINAL_REPORT.md](FINAL_REPORT.md) and visible in the code and
tests. Tell them in your own words, and only claim the parts you actually did.

### Story 1: closing an account-enumeration leak

- **Situation:** registering an existing email returned `409 already exists`.
- **Task:** make registration enumeration-safe without hurting real users.
- **Action:** changed `register_user` to return `None` for duplicates, kept the Argon2 cost identical, returned the same 202 body, emailed the real owner, audited `auth.registration_duplicate`, and updated the test to assert identical responses.
- **Result:** registration no longer reveals which emails exist; the test prevents regressions.
- *Code:* [auth_service.register_user](../backend/app/services/auth_service.py#L149), [endpoint](../backend/app/api/v1/endpoints/auth.py#L55).

### Story 2: a bug only a browser test could find

- **Situation:** invitation links required signing in, but after signing in the user landed on the dashboard instead of the invitation.
- **Task:** find why the `?next=` parameter was lost.
- **Action:** Playwright reproduced it. `GuestOnly` redirected signed-in users to `/app`, ignoring `next`. Fixed it to use `safeNext()`, which also blocks open redirects.
- **Result:** the invitation flow works end to end, and the E2E test covers it.
- *Code:* [guards.tsx](../frontend/src/auth/guards.tsx), [nav.ts](../frontend/src/lib/nav.ts).

### Story 3: making refresh safe under concurrency

- **Situation:** a dashboard fires several requests at once; when the access token expires they all hit 401.
- **Task:** avoid duplicate refreshes tripping reuse detection, without weakening theft detection.
- **Action:** a row lock (`FOR UPDATE`) on the server so exactly one rotation wins; a 5-second grace window for recently rotated tokens; and a single-flight refresh promise in the axios client.
- **Result:** `test_concurrent_refresh_yields_single_rotation` (4 parallel refreshes → one 200) and the grace-window test pass; normal multi-tab use doesn't log users out.

### Story 4: defence in depth for tenant isolation

- **Situation:** isolation relied on every query remembering `tenant_id`.
- **Task:** make a forgotten filter harmless.
- **Action:** a NOBYPASSRLS app role, FORCE RLS on tenant tables, a transaction-local tenant context via an `after_begin` hook, fail-closed defaults, and explicit system context for auth flows. Proven with raw-SQL tests.
- **Result:** cross-tenant reads and writes are blocked at the database even if application code is wrong.

---

## 3. Whiteboard drills (practise until each takes under 3 minutes)

1. **Draw the architecture** (browser → proxy → FastAPI layers → Postgres/Redis) and mark where each token lives.
2. **Draw refresh rotation** with R1 → R2 → R3, then a replay of R1, and show the table state.
3. **Draw the request pipeline** for `PATCH /memberships/{id}`: JWT → revocation → user → RLS context → membership → permissions → guards → query.
4. **Write the RLS policy** from memory and explain `FORCE`, `USING`, `WITH CHECK` and `NULLIF`.
5. **Explain the login decision tree** (unknown, bad password, unverified, zero/many tenants, MFA).
6. **Design SSO** on top of the existing `issue_session` (PKCE, state, nonce, JWKS, `user_identities`).

---

## 4. Code-reading drill

Open each file and explain it out loud in 60 seconds:

| File | What to cover |
|---|---|
| [core/security.py](../backend/app/core/security.py) | Argon2id, dummy hash, token generation, pinned JWT decode, required claims, type check |
| [api/deps.py](../backend/app/api/deps.py) | AuthContext, API key vs JWT, RLS context, `require_permission` factory, audit on denial |
| [db/session.py](../backend/app/db/session.py) | `SET ROLE`, `after_begin`, the three context modes |
| [services/auth_service.py `refresh_session`](../backend/app/services/auth_service.py#L352) | Lock, grace, family revoke, commit before raise, membership re-check |
| [services/rbac_service.py `validate_grant`/`update_role`](../backend/app/services/rbac_service.py#L82) | Escalation logic |
| [frontend/src/lib/api.ts](../frontend/src/lib/api.ts) | Memory token, CSRF, single-flight, retry-once |

---

## 5. Likely follow-ups and strong responses

| They ask | You answer |
|---|---|
| "Why not just use Auth0, Cognito or Keycloak?" | "For most products I would. Building it shows I understand the threats those products handle: rotation, reuse detection, tenant isolation. Integrating a provider would replace the login half; the RBAC and RLS layers would still be needed." |
| "What would you change?" | "Move Argon2 off the event loop, make INCR+EXPIRE atomic, add an absolute session lifetime, JWT `kid` rotation, a durable email queue, and passkeys." |
| "How do you know it works?" | "61 backend tests on real Postgres and Redis, including concurrency and attack tests, plus 9 Playwright journeys and a live smoke test. Those are the numbers from the last recorded run." |
| "Is it production-ready?" | "The security design is production-grade, and startup checks block unsafe configuration. It hasn't run under real production traffic, and there are operational gaps: retention jobs, metrics, scanning and a secret manager." |
| "What was the hardest part?" | "Getting refresh rotation right under concurrency without false theft alarms, and making RLS pool-safe with transaction-local settings." |

---

## 6. Red flags to avoid

- Saying the role in the JWT is used for authorization (it isn't).
- Saying refresh tokens are JWTs (they're opaque).
- Claiming OAuth/OIDC, SAML, passkeys or account deletion exist.
- Calling RLS "the" isolation mechanism. It's the second wall, alongside query filters.
- Quoting performance numbers. None were measured.

---

## 7. Self-check (answer without looking, then verify in the guide)

1. Access token lifetime? Refresh lifetime? Grace window?
2. Which 5 tables have RLS?
3. What makes `set_config(..., true)` pool-safe?
4. What does `validate_grant` compare?
5. Where does the browser keep each token, and which cookie flags are set?
6. What two things does logout revoke?
7. What happens when a removed member tries to refresh?
8. How are API key permissions computed?
9. Which Redis keys exist and what are their TTLs?
10. Name three things that are **not** implemented.

Answers: Chapters 10–12, 19, 17, 11, 12, 11, 20, 21, 22 and 35 of the [learning guide](COMPLETE_PROJECT_LEARNING_GUIDE.md).
