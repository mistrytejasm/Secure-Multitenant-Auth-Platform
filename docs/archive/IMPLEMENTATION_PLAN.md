# Implementation Plan

## Phase 1: Cleanup & Core Infrastructure
1. Consolidate `app/db/session.py` and `app/core/database.py` into a single async engine/sessionmaker.
2. Clean up duplicate imports in `app/api/v1/endpoints/auth.py` and `app/services/auth_service.py`.
3. Mount `health.router` in `app/main.py` with real DB + Redis health checks.
4. Add structured logging (`app/core/logging.py`), request ID middleware (`app/middleware/request_context.py`), security headers, and strict CORS.

## Phase 2: Database Schema & Alembic Migrations
1. Add models: `PasswordResetToken`, `MfaMethod`, `MfaRecoveryCode`, `ApiKey`, `AuditLog`, `LoginAttempt`, `Invitation`.
2. Generate and apply Alembic migration.
3. Add PostgreSQL RLS policies for tenant-scoped tables (`roles`, `tenant_memberships`, `api_keys`, `invitations`, `audit_logs`).

## Phase 3: Complete Authentication System
1. Redis rate limiting utility (`app/core/rate_limit.py`) for login, register, verify-email, forgot-password, MFA, and refresh.
2. Redis `jti` denylist check in `get_current_token_payload` + `logout` + `logout-all`.
3. Resend email verification, `forgot-password`, `reset-password`, `change-password`.
4. TOTP MFA (`pyotp` + `cryptography` Fernet encryption + hashed recovery codes + MFA login challenge).
5. OIDC / OAuth2 (Authorization Code Flow + PKCE + state/nonce validation for Google/Microsoft).

## Phase 4: Multi-Tenant RBAC, Invitations & API Keys
1. Seed system permissions catalog (`users:*`, `roles:*`, `memberships:*`, `settings:*`, `audit_logs:read`, `api_keys:*`).
2. Implement `get_current_user`, `get_current_tenant`, `get_current_membership`, `require_permission`.
3. Implement Role Management APIs, Membership & Invitation APIs, API Key Management APIs, and Audit Log API.

## Phase 5: Frontend (React + TypeScript + Vite + Tailwind CSS)
1. Scaffold `frontend/` with Vite, React, TypeScript, Tailwind CSS, React Router, TanStack Query, React Hook Form, Zod.
2. Build public pages (Landing, Register, Login, Verify Email, Resend Verification, Forgot/Reset Password, MFA Challenge, Unauthorized, 404).
3. Build authenticated dashboard (Profile, Tenant Selector, Members, Roles & Permissions, Invitations, API Keys, Audit Logs, Security Settings).

## Phase 6: Testing, Docker & Final Documentation
1. Backend unit, integration, and multi-tenant authorization security tests (`pytest`, `httpx`).
2. Playwright E2E tests covering Registration, Login, RBAC, Tenant Isolation, Session Security, and Password Reset.
3. Update `docker-compose.yml` (Postgres, Redis, Mailpit, Backend, Frontend) and Dockerfiles.
4. Run Ruff, Bandit, Alembic check, TypeScript check, Vite build, and Playwright.
5. Write `docs/FINAL_IMPLEMENTATION_REPORT.md`, `docs/API_DOCUMENTATION.md`, `docs/SECURITY_ARCHITECTURE.md`, `docs/LOCAL_SETUP.md`, and `docs/TESTING_GUIDE.md`.
