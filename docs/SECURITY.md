# Security model

| Threat | Control | Verified by |
|---|---|---|
| Password cracking after a DB leak | Argon2id (pwdlib); tokens, recovery codes and API keys stored as hashes; TOTP secrets encrypted with Fernet | `test_security.py`, MFA tests |
| Credential stuffing / brute force | Redis rate limits: 5 failures per account+IP and 100 per IP per 15 min; MFA 5 per 5 min; generic errors | `test_login_rate_limited`, `test_mfa_login_is_rate_limited`, smoke check |
| Account enumeration | Identical responses and hashing cost for register, resend and forgot; "unverified" is revealed only after the correct password | integration tests + smoke checks |
| Token theft via XSS | Refresh token in an HttpOnly cookie; access token only in memory; strict CSP on API responses and the nginx image | Playwright asserts no tokens in storage or `document.cookie` |
| CSRF | Refresh cookie is `SameSite=Strict` and path-scoped; cookie refresh and logout require a double-submit `X-CSRF-Token` | `test_cookie_transport_and_csrf` |
| Refresh-token theft / replay | Rotation, family revocation on reuse, audit event `auth.refresh_token_reuse_detected` | replay tests (pytest + live) |
| Stale access after logout or password change | `jti` denylist and per-user cutoff in Redis | logout-all / change / reset tests |
| JWT forgery or confusion | Algorithm pinned; issuer, audience, `type` and required claims enforced; MFA challenge can't be used as an access token | unit tests |
| Cross-tenant access (IDOR) | Tenant-scoped queries returning 404, plus PostgreSQL FORCE RLS under a non-bypass role | `test_tenant_isolation.py` (12 scenarios), `test_rls.py` |
| Privilege escalation | Grant ⊆ own permissions; no self-edit; can't manage higher roles; system roles immutable; last-admin guard; API key scopes ∩ creator's current role | escalation tests |
| Mass assignment | All request models are `extra="forbid"` | `is_admin` / `is_superuser` rejected (422) |
| Invitation hijack | Token emailed only, hashed, single-use, expires, bound to the invited email | invitation tests |
| Open redirect | `?next=` accepted only as a same-app path (no `//`, no `\`) | `safeNext` |
| Clickjacking / sniffing | `X-Frame-Options: DENY`, `nosniff`, Referrer-Policy, Permissions-Policy, COOP; HSTS when `COOKIE_SECURE` | header smoke check |
| Secret leakage in logs | Logs carry event names and exception *types* only; never passwords, tokens, keys or MFA secrets | code review |
| Insecure production config | Startup refuses a short JWT secret, a missing MFA key or `COOKIE_SECURE=false` in production | config validator |

## Operational guidance

- Generate `JWT_SECRET_KEY` (64 random bytes) and `MFA_ENCRYPTION_KEY` (a Fernet key) per environment, and store them in a secret manager.
- Serve over HTTPS only, and set `COOKIE_SECURE=true`.
- Run migrations as the database owner. The API itself switches to `saas_app` (NOBYPASSRLS).
- Put the API behind a proxy that sets `X-Forwarded-For` (uvicorn runs with `--proxy-headers`) so rate limits see real client IPs. Restrict `--forwarded-allow-ips` to that proxy in production.
- Rotate the JWT secret by deploying a new key. All sessions must then re-authenticate.
