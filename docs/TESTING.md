# Testing guide

## 1. Backend test suite (pytest)

```bash
docker compose up -d postgres redis
cd backend
pytest                      # or: pytest --cov=app
```

- The tests use a separate database named `<POSTGRES_DB>_test`. The fixture refuses to run against any database whose name doesn't end in `_test`. Migrations run at session start, and tables are truncated between tests.
- Redis DB 15 is used and flushed per test. Emails go to an in-memory outbox.
- Layout:
  - `tests/unit`: hashing and JWT.
  - `tests/integration`: auth flows, MFA, API keys.
  - `tests/security`: tenant isolation scenarios, privilege escalation, RLS checked directly in PostgreSQL.

## 2. Live API smoke test

Runs 76 checks against real running servers, using real emails delivered to Mailpit:

```bash
docker compose up -d postgres redis mailpit
cd backend && uvicorn app.main:app --port 8000
cd frontend && npm run dev -- --host 127.0.0.1
python backend/scripts/smoke_e2e.py http://127.0.0.1:5173 http://127.0.0.1:8025
```

It creates uniquely named users and organizations in the **development** database and doesn't delete anything.

## 3. Browser end-to-end (Playwright)

```bash
cd frontend
npx playwright test          # uses the installed Chrome (set E2E_BROWSER_CHANNEL=msedge for Edge)
npx playwright show-report
```

Flows covered:
- Landing page, 404, and the protected-route redirect.
- Register, verify via the Mailpit link, sign in; the session survives a reload; no tokens in storage.
- Create a custom role with the permission editor.
- Invite by email; the invitee registers, signs in through the link, accepts, and gets permission-limited navigation; the unauthorized page and the organization switcher work.
- API key shown once, used, revoked, then rejected.
- MFA enrollment (QR and secret), recovery codes, a failed code, and a TOTP sign-in.
- Settings, audit-log filter, session list, sign out everywhere.
- Forgot password, emailed link, reset, old password rejected, new password works.
- Mobile layout.

Screenshots of each screen are written to `e2e-screenshots/` (git-ignored).

> **Rate limits:** re-running the live suites many times within 15 minutes can trigger the per-IP
> email/register limits (by design). Wait, or clear only the rate-limit counters in the dev Redis:
> `docker exec saas_redis sh -c "redis-cli --scan --pattern 'rl:*' | xargs -r redis-cli del"`.

## 4. Static analysis

```bash
cd backend && ruff check app tests && ruff format --check app tests && bandit -c pyproject.toml -r app
cd frontend && npm run lint && npm run build    # tsc type-check + production bundle
```
