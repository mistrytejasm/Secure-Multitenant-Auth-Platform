# Testing and Deployment

Companion to Chapters [27](COMPLETE_PROJECT_LEARNING_GUIDE.md#chapter-27--docker),
[28](COMPLETE_PROJECT_LEARNING_GUIDE.md#chapter-28--testing-strategy) and
[30](COMPLETE_PROJECT_LEARNING_GUIDE.md#chapter-30--production-operations) of the learning guide.
For how to start the stack, see the README's **How to run it** section ([README.md](../README.md)).

---

## Part A: Testing

### A1. Test pyramid for this project

```
                 ┌─────────────────────┐
                 │ Playwright (9)      │  real Chrome, real SMTP via Mailpit
                 ├─────────────────────┤
                 │ Live smoke script   │  HTTP against running servers (76 checks last run)
                 ├─────────────────────┤
                 │ Security tests      │  RLS via raw SQL + cross-tenant/escalation attacks
                 ├─────────────────────┤
                 │ Integration tests   │  every auth flow through the ASGI app, real PG + Redis
                 ├─────────────────────┤
                 │ Unit tests          │  JWT, hashing, password policy
                 └─────────────────────┘
          static: ruff (E,F,I,B,UP,S,ASYNC) · bandit · tsc · oxlint
```

Last recorded results ([FINAL_REPORT.md](FINAL_REPORT.md)): **61/61 pytest, 89% coverage · 76/76 smoke · 9/9 Playwright**.
Re-run them to confirm on your machine.

### A2. Backend test harness ([tests/conftest.py](../backend/tests/conftest.py))

| Mechanism | Detail |
|---|---|
| Separate database | `TEST_DATABASE_URL`, or `DATABASE_URL` from `.env` with `_test` appended to the DB name; an assertion refuses any other name |
| Migrations | `alembic upgrade head` once per session (`pytest_sessionstart`) |
| Clean state | All tables except `alembic_version` and `permissions` are truncated once per session; Redis DB 15 is `FLUSHDB`ed before **each** test; the email outbox is cleared |
| Environment | `APP_ENV=test`, `EMAIL_BACKEND=memory`, `REFRESH_REUSE_GRACE_SECONDS=0`, a test JWT secret |
| HTTP client | `httpx.AsyncClient(ASGITransport(app), client=("203.0.113.10", 50000))` |
| Admin access | `admin_engine` / `db_exec` for assertions that bypass RLS |
| Helpers | [tests/helpers.py](../backend/tests/helpers.py): `signup`, `register`, `login`, `add_member`, `create_role`, `role_id`, `last_email_token` |

One-time setup: create the test database next to the development one, e.g.
`docker exec -it saas_postgres createdb -U <POSTGRES_USER> <POSTGRES_DB>_test`.

### A3. Test inventory

| File | Tests |
|---|---|
| [unit/test_security.py](../backend/tests/unit/test_security.py) | `argon2id_hash_and_verify`, `token_hash_is_sha256_hex`, `access_token_roundtrip_has_required_claims`, `alg_none_rejected`, `wrong_claims_rejected` (parametrised), `wrong_signing_key_rejected`, `mfa_challenge_token_cannot_be_used_as_access_token`, `password_policy_rejects_weak` / `accepts_strong` (parametrised) |
| [integration/test_auth_flows.py](../backend/tests/integration/test_auth_flows.py) | registration (2), email verification (3), login (2), refresh (3), logout/sessions (2), passwords (2), cookie+CSRF, multi-tenant login |
| [integration/test_mfa_and_api_keys.py](../backend/tests/integration/test_mfa_and_api_keys.py) | MFA enrolment+challenge, MFA disable, API key lifecycle, key ⊆ creator, MFA login rate limit |
| [security/test_rls.py](../backend/tests/security/test_rls.py) | 7 RLS tests |
| [security/test_tenant_isolation.py](../backend/tests/security/test_tenant_isolation.py) | tests 1–12 (+7b), invitation misuse, escalation guards, last Admin, concurrent no-leak |
| [e2e/app.spec.ts](../frontend/e2e/app.spec.ts) | 9 browser journeys |
| [scripts/smoke_e2e.py](../backend/scripts/smoke_e2e.py) | live HTTP checks through the Vite proxy with tokens read from Mailpit |

### A4. Commands

```bash
# backend (from backend/, venv active)
pytest                                     # everything
pytest tests/unit -q                       # fast
pytest tests/security -v                   # isolation suite
pytest -k refresh -v                       # by keyword
pytest --cov=app --cov-report=term-missing
ruff check app tests && ruff format --check app tests
bandit -c pyproject.toml -r app

# frontend (from frontend/)
npm run typecheck && npm run lint && npm run build
npx playwright test                        # API :8000, Vite 127.0.0.1:5173, Mailpit :8025 running
npx playwright show-report                 # HTML report (traces and screenshots kept on failure)

# live smoke (from the repo root, servers running)
python backend/scripts/smoke_e2e.py http://127.0.0.1:5173 http://127.0.0.1:8025
```

Playwright settings ([playwright.config.ts](../frontend/playwright.config.ts)): `channel: "chrome"`
(override with `E2E_BROWSER_CHANNEL`), base URL `E2E_BASE_URL`, one worker, 90 s test timeout.

### A5. Writing a new test: the pattern

*Illustrative example of the house style. This test is **not** in the repository; it uses the real helpers from `tests/helpers.py`.*

```python
async def test_something_cannot_cross_tenants(client, db_exec):
    a = await signup(client, "a")                  # owner of tenant A
    b = await signup(client, "b")                  # owner of tenant B
    rid_b = await role_id(client, b, "Member")
    r = await client.delete(f"{API}/roles/{rid_b}", headers=a.h)
    assert r.status_code == 404                    # not 403: existence isn't revealed
    rows = await db_exec("SELECT count(*) FROM roles WHERE id = :i", i=rid_b)
    assert rows[0][0] == 1                         # and nothing changed
```

Assert on the **response** and on the **database state**.

---

## Part B: Deployment

### B1. Images

| Image | Base | User | Port | Health |
|---|---|---|---|---|
| backend | `python:3.14-slim` | `appuser` (uid 10001) | 8000 | `HEALTHCHECK` → `/health/live`; compose → `/health/ready` |
| frontend | build `node:24-alpine` → run `nginxinc/nginx-unprivileged:1.29-alpine` | non-root (image default) | 8080 | — |

Backend start command: `uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips "*" --no-server-header`.
The entrypoint runs `alembic upgrade head` first if `RUN_MIGRATIONS=true`.

### B2. Compose profiles

```bash
docker compose up -d postgres redis mailpit         # infra only
docker compose --profile app up -d --build          # + backend + frontend
docker compose logs -f backend
docker compose --profile app down                   # stop (keeps volumes)
docker compose down -v                              # ⚠️ deletes DB and Redis data
```

### B3. Production checklist

> The project has been verified locally and in Docker only. This is the checklist to work through
> before a real deployment, not a record of one.

**Configuration**
- [ ] `APP_ENV=production` (enforces the four startup checks below)
- [ ] `JWT_SECRET_KEY` ≥ 32 characters, random, from a secret store
- [ ] `MFA_ENCRYPTION_KEY` (Fernet), from a secret store, **backed up** (losing it locks out MFA users)
- [ ] `COOKIE_SECURE=true`, HTTPS end to end
- [ ] `CORS_ORIGINS` exact; `TRUSTED_HOSTS` exact; `FRONTEND_URL` = the public HTTPS URL
- [ ] `EMAIL_BACKEND=smtp` with real credentials and `SMTP_STARTTLS=true`
- [ ] `DATABASE_URL` uses a non-superuser role (ideally the app role directly)

**Network and proxy**
- [ ] API reachable only through the reverse proxy / load balancer
- [ ] `--forwarded-allow-ips` set to the proxy's address instead of `*`
- [ ] Postgres and Redis not publicly reachable; Redis password/ACL and TLS if it crosses networks

**Release process**
- [ ] Database backup before migrating
- [ ] `alembic upgrade head` as a one-off job (`RUN_MIGRATIONS=false` on app replicas)
- [ ] Readiness probe `/health/ready`, liveness `/health/live`
- [ ] Smoke test against staging (`scripts/smoke_e2e.py`)

**Operations**
- [ ] Ship logs (request IDs included) to central logging
- [ ] Alerts on `auth.refresh_token_reuse_detected`, spikes in `auth.login_failed` and `authz.denied`
- [ ] Retention jobs for `login_attempts`, `audit_logs` and expired tokens (⚠️ none exist yet)
- [ ] Dependency and image scanning (`pip-audit`, `npm audit`, Trivy) (⚠️ not set up in this repo)
- [ ] Postgres backups + restore drills; Redis persistence (AOF is enabled in compose)

### B4. Rollback

- App: redeploy the previous image tag (the API is stateless).
- DB: `alembic downgrade <rev>` only if the migration is reversible and the data allows it. Prefer
  forward fixes. The RLS downgrade removes the policies, which **weakens isolation**, so treat it as an emergency-only action.

### B5. Scaling

- Horizontal API replicas sharing Postgres and Redis.
- Per-process pool `pool_size=10, max_overflow=20`, so size Postgres connections to match.
- Argon2 is CPU-bound on the event loop: more workers, or move hashing to a thread pool (⚠️ not implemented).
