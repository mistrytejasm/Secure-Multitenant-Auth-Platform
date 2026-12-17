# Authentication Flows: All Sequence Diagrams

Every authentication flow in one place, each with its endpoint, service function and test.
The explanations are in Part 3 of the [learning guide](COMPLETE_PROJECT_LEARNING_GUIDE.md#part-3-authentication).

Notation: `→` request, `←` response, `[DB]` PostgreSQL, `[R]` Redis, `[M]` mail. All paths are under `/api/v1`.

---

## 1. Registration

Endpoint `POST /auth/register` → [auth_service.register_user](../backend/app/services/auth_service.py#L149) · test `test_registration_creates_tenant_admin_and_hashed_token`

```
Client                         API                                         [DB]                    [M]
 │ → {name,email,password,company}
 │                             rl:register:{ip} (20/h)  ──[R]
 │                             validate StrongPassword, extra=forbid
 │                             set_system_context
 │                             SELECT users.id WHERE email=lower(:email) ───►
 │                 ┌─ exists ──┤ hash_password() (timing), audit registration_duplicate, COMMIT
 │                 │           │                                                  account-exists mail ──►
 │                 └─ new ─────┤ INSERT tenants, users(argon2id)
 │                             │ INSERT roles Admin/Member + role_permissions (17 / 4)
 │                             │ INSERT tenant_memberships(Admin)
 │                             │ INSERT email_verification_tokens(sha256, +30 min)
 │                             │ audit auth.registered, COMMIT ─────────────►
 │                             │   (IntegrityError on a race → treated as duplicate)
 │                             │                                                  verify mail (link) ──►
 │ ← 202 "Registration received. Check your email to verify your account."  (identical in both branches)
```

## 2. Email verification and resend

`POST /auth/verify-email`, `POST /auth/resend-verification` · tests `test_email_verification_single_use_and_expiry`, `test_concurrent_verification_has_one_winner`, `test_resend_verification_invalidates_old_link`

```
verify:  → {token}  rl:verify:{ip}
         SELECT email_verification_tokens WHERE token_hash=sha256(token) FOR UPDATE
         invalid | used | expired → 400 "Invalid or expired verification link."
         users.is_email_verified=true; used_at=now; audit; COMMIT → 200

resend:  → {email}  rl:resend:{ip} (20/15m), rl:resend-acct:{h(email)} (3/15m)
         user exists AND unverified AND active?
             yes → UPDATE older tokens used_at=now; INSERT new token; COMMIT; mail
         ← 202 "If the address is registered, you will receive an email shortly." (always)
```

## 3. Login: all branches

`POST /auth/login` → [auth_service.login](../backend/app/services/auth_service.py#L243) · tests `test_login_failures_are_generic`, `test_login_rate_limited`, `test_multi_tenant_login_requires_selection`

```
→ {email, password, tenant_slug?}   [+ X-Token-Transport: cookie from browsers]
  rl:login-ip:{ip} ≤100/15m ; rl:login:{ip}:{h(email)} ≤5/15m
  user = by lower(email)
  ├─ none           → dummy argon2 → login_attempt(unknown_email)                  → 401 generic
  ├─ bad password   → login_attempt + audit login_failed(bad_password)              → 401 generic
  ├─ inactive       → (same)                                                        → 401 generic
  ├─ unverified     → (same)                                                        → 403 "Email address not verified."
  ├─ memberships (system ctx; active membership, active tenant; filtered by slug)
  │    ├─ 0         →                                                               → 401 generic
  │    ├─ >1        → ← 200 {status:"tenant_selection_required", tenants:[{slug,name,role}]}
  │    └─ 1
  ├─ mfa_enabled    → audit mfa_challenge_issued → ← 200 {status:"mfa_required", mfa_token}
  └─ else           → issue_session: INSERT refresh_tokens(new family) ; JWT access
                      login_attempt(success); audit login_succeeded; COMMIT
                      reset rl:login:{ip}:{h(email)}
                      ← 200 {status:"authenticated", access_token, expires_in:900, refresh_token?}
                         cookie transport: no refresh_token in the body;
                         Set-Cookie refresh_token (HttpOnly, Path=/api/v1/auth, SameSite=Strict[, Secure])
                         Set-Cookie csrf_token   (readable, Path=/, SameSite=Strict[, Secure])
generic = "Invalid email, password, or organization."
```

## 4. MFA step-up at login

`POST /auth/login/mfa` → [auth_service.complete_mfa_login](../backend/app/services/auth_service.py#L294) · tests `test_mfa_enrollment_and_login_challenge`, `test_mfa_login_is_rate_limited`

```
→ {mfa_token, code | recovery_code}
  neither given → 422
  decode mfa_token (type=mfa_challenge, 5 min) → 401 if invalid
  rl:mfa-login:{sub} ≤5/5m
  user active & mfa_enabled?                                     → 401 if not
  verify_second_factor:
     code:     decrypt Fernet seed → TOTP verify ±1 step → [R] SET mfa:used:{user}:{code} NX EX 120
     recovery: SELECT unused code_hash FOR UPDATE → used_at=now
     fail → audit auth.mfa_failed, COMMIT                         → 401 "Invalid authentication code."
  [R] SET mfa:challenge:{jti} NX EX 360 → already set            → 401 "MFA challenge has already been used."
  membership in tid still active?                                → 401 generic
  issue_session; audit login_succeeded {mfa: totp|recovery_code}; COMMIT
← 200 {status:"authenticated", …}  (cookies as in login)
```

## 5. Authenticated request

Every protected endpoint → [deps.get_auth_context](../backend/app/api/deps.py#L93)

```
→ Authorization: Bearer <JWT>
  decode: pinned alg, iss, aud, required claims, type=access, UUID sub/tid     → 401
  [R] EXISTS revoked:jti:{jti} ; GET revoked:user:{sub} vs iat                  → 401 "Token has been revoked."
  [DB] users: exists, active, verified                                          → 401
  set_tenant_context(tid)  → transaction-local RLS context
  [DB] tenant ⋈ membership ⋈ role (active, active)                              → 403
  [DB] role permissions → AuthContext
  require_permission(codes) missing → audit authz.denied, COMMIT                → 403
  endpoint
```

## 6. Refresh rotation (happy path, reuse, grace)

`POST /auth/refresh` → [auth_service.refresh_session](../backend/app/services/auth_service.py#L352) · tests `test_refresh_rotation_replay_and_family_revocation`, `test_refresh_grace_window_does_not_kill_family`, `test_concurrent_refresh_yields_single_rotation`, `test_cookie_transport_and_csrf`

```
→ {refresh_token}           (API client)
→ cookie refresh_token + header X-CSRF-Token == cookie csrf_token   (browser; mismatch → 403)
  rl:refresh:{ip} ≤120/min
  set_system_context
  SELECT refresh_tokens WHERE token_hash=sha256(raw) FOR UPDATE      ← serialises concurrent callers
  ├─ not found                                    → 401 "Invalid refresh token."
  ├─ revoked_at set
  │    ├─ replaced_by_id set AND revoked < 5 s ago → 401 (family untouched: grace)
  │    └─ otherwise → UPDATE family SET revoked_at=now WHERE revoked_at IS NULL
  │                    audit auth.refresh_token_reuse_detected; COMMIT → 401
  ├─ expired → revoked_at=now; COMMIT             → 401
  ├─ user/tenant/membership not active → revoke family; COMMIT → 401
  └─ valid → INSERT new token (same family) ; old.revoked_at=now ; old.replaced_by_id=new.id ; COMMIT
← 200 {access_token, expires_in, refresh_token?}  (+ new cookies)
```

Theft timeline (also in [Chapter 11](COMPLETE_PROJECT_LEARNING_GUIDE.md#chapter-11--refresh-tokens-and-rotation)):

```
t0  victim login → R1
t1  victim refresh(R1) → R2               (R1 revoked, replaced_by=R2)
t2  attacker refresh(R1) > 5 s later       → reuse → family revoked (R2 dead) → 401
t3  victim refresh(R2)                     → 401 → signs in again (a new family); the attacker has nothing
```

## 7. Frontend: silent refresh with single-flight

[frontend/src/lib/api.ts](../frontend/src/lib/api.ts)

```
GET /x (expired A) ─401─┐
GET /y (expired A) ─401─┼─► refreshAccessToken()  ── one POST /auth/refresh (cookie + CSRF) ──► A'
GET /z (expired A) ─401─┘        (shared promise)                                              │
           ◄──────────── each request retried once with Bearer A' ◄────────────────────────────┘
refresh fails → onSessionExpired() → AuthContext.clear() → guards redirect to /login?next=…
page load → refreshAccessToken() → GET /users/me → authenticated | anonymous
```

## 8. Logout, logout-all, session revoke

Tests `test_logout_revokes_refresh_and_access_token`, `test_logout_all_and_session_management`

```
POST /auth/logout     → refresh (body, or cookie+CSRF) → revoke family, audit auth.logout
                        Bearer present → [R] SET revoked:jti:{jti} EX (exp-now)
                        clear cookies → 200
POST /auth/logout-all → (auth) revoke all user refresh tokens; [R] SET revoked:user:{id}=now EX 960
                        audit; clear cookies → 200
GET  /auth/sessions   → active refresh tokens per family + current flag (from the cookie)
DELETE /auth/sessions/{family_id} → must belong to the user (else 404) → revoke family → 200
```

## 9. Password reset and change

Tests `test_password_reset_flow`, `test_change_password_policy_and_revocation`

```
POST /auth/forgot-password → rl:forgot:{ip}, rl:forgot-acct:{h(email)}
      user exists & active → older tokens used; new token (15 min); audit; mail
      ← 202 (always)
POST /auth/reset-password {token,new_password} → rl:reset:{ip}
      SELECT token FOR UPDATE; invalid → 400
      hash new password; is_email_verified=true; used_at=now
      revoke all refresh tokens; [R] revoked:user cutoff; audit → 200
POST /auth/change-password (user session) → rl:chpw:{user} 5/5m
      current wrong → 401; same as old → 400
      hash; revoke all; cutoff; audit; issue a fresh session for the current tenant → 200 tokens
```

## 10. MFA enrolment and management

```
POST /mfa/setup         → pyotp.random_base32 → Fernet → mfa_methods(is_verified=false)
                           ← {secret, provisioning_uri, qr_code (SVG data URI)}
POST /mfa/verify-setup  → rl 5/5m; TOTP verify + replay marker → is_verified, mfa_enabled
                           → 8 recovery codes (SHA-256 stored) ← shown once; audit mfa.enabled
GET  /mfa/status        ← {enabled, recovery_codes_remaining}
POST /mfa/recovery-codes→ password + TOTP → new 8 codes
POST /mfa/disable       → password + (TOTP | recovery) → delete method + codes; mfa_enabled=false
```

## 11. Invitation acceptance

[membership_service.accept_invitation](../backend/app/services/membership_service.py#L219) · test `test_invitation_token_reuse_and_wrong_recipient`

```
Admin: POST /invitations {email, role_id} → role must be in the tenant (404) and ⊆ the admin's permissions (403)
       already a member → 409 ; older pending invites → revoked ; new token (7 days) ; mail
Invitee (signed in): POST /invitations/accept {token}
       system ctx: SELECT invitation FOR UPDATE ; invalid/expired/not pending → 400
       invitation.email ≠ user.email → 403
       tenant ctx: tenant active? ; INSERT membership(role) unless it exists ; status=accepted ; audit
       ← 200 {message, tenant_slug, tenant_name} → the SPA's button calls switchTenant(slug) to open it
```

## 12. Tenant switch

```
POST /auth/switch-tenant {tenant_slug} (user token)
     active membership in that slug? else 403
     issue_session (a NEW refresh family) ; audit auth.tenant_switched
     ← tokens ; the SPA clears its query cache and reloads /users/me
```
