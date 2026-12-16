# Security Audit Report

**Date:** 2026-12-16  
**Scope:** FastAPI Backend, PostgreSQL, Redis, Authentication & Authorization Flows

## 1. Resolved Issues
- **Role-Membership Relationship Bug:** Fixed missing `memberships` relationship on `Role` in `app/models/role.py`.
- **Duplicate OpenAPI Routes:** Removed duplicate `auth.router` inclusion in `app/api/v1/router.py`.

## 2. Open Security Findings & Remediations

| Severity | Finding | Remediation |
| :--- | :--- | :--- |
| **High** | **No Rate Limiting** on `/auth/login`, `/auth/register`, `/auth/verify-email`, `/auth/refresh` | Implement Redis-backed sliding/fixed window rate limiting by IP and account identifier. |
| **High** | **No Access Token Revocation on Logout** | Add Redis `jti` denylist check in `get_current_token_payload` and populate `revoked:{jti}` on logout. |
| **High** | **No RBAC Enforcement** | Seed permission catalog, implement `require_permission()` dependency, and enforce on all admin/tenant routes. |
| **High** | **No PostgreSQL Row-Level Security (RLS)** | Enable RLS on tenant-scoped tables and set `SET LOCAL app.current_tenant_id` per transaction. |
| **Medium** | **Missing Security Headers & CORS Policy** | Add CORS allowlist, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Strict-Transport-Security`, and `Request-ID` middleware. |
| **Medium** | **No Audit Logging** | Create `audit_logs` and `login_attempts` tables; log auth/authz events without ever logging secrets or raw tokens. |
| **Medium** | **No MFA or Password Reset** | Implement TOTP MFA with encrypted secrets + hashed backup codes, and single-use hashed password reset tokens. |
| **Low** | **Duplicate DB Engine** | Consolidate `app/core/database.py` and `app/db/session.py` into a single engine/sessionmaker. |
