# Documentation Progress Checklist

Tracks the learning-documentation set. If work stops part-way, resume from the
first unchecked item and do **not** regenerate checked items.

Source of truth: the repository itself (backend/, frontend/, docker-compose.yml).
Every chapter was written after reading the files it links to.

## Main guide — `docs/COMPLETE_PROJECT_LEARNING_GUIDE.md`

- [x] Front matter, how to read, table of contents
- [x] Part 1 — Ch 1 What we are building · Ch 2 Architecture · Ch 3 Tech stack
- [x] Part 2 — Ch 4 Project structure · Ch 5 FastAPI fundamentals · Ch 6 Database design & migrations
- [x] Part 3 — Ch 7 Registration · Ch 8 Email verification · Ch 9 Login · Ch 10 JWT access tokens
- [x] Part 3 — Ch 11 Refresh-token rotation · Ch 12 Logout & sessions · Ch 13 Password reset/change · Ch 14 MFA · Ch 15 OAuth/OIDC (not implemented)
- [x] Part 4 — Ch 16 AuthN vs AuthZ · Ch 17 RBAC · Ch 18 FastAPI authorization deps · Ch 19 Multi-tenant isolation
- [x] Part 5 — Ch 20 API keys · Ch 21 Redis & rate limiting · Ch 22 Security best practices
- [x] Part 6 — Ch 23 Frontend architecture · Ch 24 Login/Register UI · Ch 25 Auth state · Ch 26 Dashboard & role-based UI
- [x] Part 7 — Ch 27 Docker · Ch 28 Testing strategy · Ch 29 End-to-end journey · Ch 30 Production operations
- [x] Part 8 — Ch 31 Interview scripts · Ch 32 Interview Q&A (100+)
- [x] Part 9 — Ch 33 Glossary pointer · Ch 34 Common mistakes · Ch 35 Cheat sheet

## Supporting documents

- [x] `docs/ARCHITECTURE_DEEP_DIVE.md`
- [x] `docs/DATABASE_SCHEMA_EXPLAINED.md`
- [x] `docs/AUTHENTICATION_FLOW.md`
- [x] `docs/AUTHORIZATION_AND_RBAC.md`
- [x] `docs/MULTI_TENANT_SECURITY.md`
- [x] `docs/FRONTEND_ARCHITECTURE.md`
- [x] `docs/TESTING_AND_DEPLOYMENT.md`
- [x] `docs/INTERVIEW_PREPARATION.md`
- [x] `docs/GLOSSARY.md`

## Final validation

- [x] Every relative link points to a file that exists
- [x] Quoted code matches the repository
- [x] Endpoint list matches the routers; table list matches the migrations
- [x] No secrets, real tokens or personal data in the docs
- [x] Unimplemented features clearly labelled (OAuth/OIDC, email change, account deletion, background job queue, users:create/update/delete endpoints, `require_role` usage, `department` column)

## Other requested updates

- [x] README: detailed "How to run it" (prerequisites, .env, local dev for backend and frontend, Docker, stopping, troubleshooting)
