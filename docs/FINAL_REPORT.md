# Final implementation report

_Date: 2026-12-16 · Environment: Windows 11, Python 3.14, Node 24, PostgreSQL 17, Redis 7.4, Mailpit 1.27, Chrome (local)_

## Summary

The project was restructured into a `backend/` and `frontend/` monorepo. Every critical and high-severity defect
found in the initial audit was fixed, and the frontend was rebuilt from scratch. Everything below was **run**,
not assumed.

| Suite | Result |
|---|---|
| Backend pytest (unit + integration + security, real Postgres/Redis) | **61 / 61 passed**, 89% line coverage |
| Live API smoke (`backend/scripts/smoke_e2e.py`, real SMTP via Mailpit, via the Vite proxy) | **76 / 76 checks passed** |
| Browser E2E (Playwright, local Chrome) | **9 / 9 flows passed** |
| `ruff check` + `ruff format --check` (backend) | clean |
| `bandit` (backend) | 0 issues |
| `tsc -b` + `vite build` (frontend) | clean |
| `oxlint` (frontend) | 0 errors, 2 warnings (dev-only fast-refresh hints for co-located hooks) |
| `docker build` backend and frontend images | both succeed; backend image runs as non-root `appuser` |

The initial audit of the code handed over by the previous agent scored **47/63** live checks, with several
critical failures. All of these are now fixed and covered by tests:

- Refresh endpoint crashed (500).
- Admins lacked permissions.
- RBAC was bypassable by role *name*.
- Privilege escalation and removal of the last admin were possible.
- API-key authentication didn't work.
- MFA wasn't enforced at login.
- Access tokens survived logout.
- There was no rate limiting and no RLS.
- Emails were never delivered.

## Issues found and fixed during this final pass

1. **Account enumeration on registration:** a duplicate email returned `409 "already exists"`. It now returns the
   same 202 with the same hashing cost, and the real owner receives an "already registered" email.
   Covered by an updated pytest and a live check.
2. **Invitation sign-in redirect bug (found by Playwright):** after signing in from an invitation link, the user
   landed on the dashboard instead of returning to accept the invitation, because the guest-route guard raced
   the login page's redirect. `GuestOnly` now honours a validated `?next=`.
3. Accepting an invitation now returns the joined organization's slug, so "Open the organization" switches
   to the right one instead of guessing.
4. A `python -O`-stripped `assert` in the auth context became an explicit error, and health-check failures are now logged instead of silently swallowed.
5. The UI hard-coded "10" recovery codes; the backend issues 8.
6. Audit-log filter event names were aligned with the backend (`auth.login_succeeded`, …).

## What was verified end to end (browser)

- Registration with a live password-strength meter.
- Verification link taken from the actual email in Mailpit.
- Sign-in error states.
- The session survives a page reload through the HttpOnly cookie, and **no token is present in localStorage, sessionStorage or `document.cookie`**.
- Custom role creation with the permission editor (only grantable permissions are enabled).
- Inviting a teammate by email. The invitee:
  - registers and signs in through the invitation link;
  - joins with the *Support* role;
  - sees only the navigation the role allows;
  - is shown the "no access" page when deep-linking to Roles;
  - can switch organizations.
- API key creation (shown once), a real API call with it, revocation, and rejection after revocation.
- MFA enrollment by QR and manual secret, the recovery-codes dialog, a wrong code rejected, and TOTP sign-in.
- Organization rename, audit-log filtering, the session list, "sign out everywhere" (the refresh cookie is dead afterwards).
- Forgot password, emailed link, reset; the old password is rejected and the new one works.
- Mobile layout.

## Not implemented / limitations

- **OIDC / social login (e.g. Google): not implemented.** It needs provider credentials and is out of the current scope.
- Email change and self-service account deletion are not implemented.
- The full `docker compose --profile app up` stack was **built but not run** in this session, because the dev
  servers were using the same ports. Images build successfully and the backend image imports and runs as non-root.
- The frontend dark theme follows the OS setting; there is no manual toggle.
- Two oxlint fast-refresh warnings remain by design (`useAuth`/`useToast` live beside their providers).
- The `README.md` commit to the `dev` branch could not be pushed (`403` — the local git credentials belong to an
  account without access to the repository). Nothing else has been committed.
