# Frontend Architecture

Companion to Part 6 ([Chapters 23–26](COMPLETE_PROJECT_LEARNING_GUIDE.md#chapter-23--frontend-architecture)) of the learning guide.
Source: [frontend/src](../frontend/src).

---

## 1. Stack

| Concern | Library | Notes |
|---|---|---|
| UI | React 19 + TypeScript | `StrictMode` on |
| Build/dev server | Vite 8 | Dev proxy for `/api` and `/health` ([vite.config.ts](../frontend/vite.config.ts)), `strictPort: 5173`, no production source maps |
| Routing | React Router 7 | Guards as components |
| Server state | TanStack Query 5 | `staleTime` 15 s; no refetch on window focus; no retry on 4xx |
| HTTP | axios | One instance with interceptors |
| Icons | lucide-react | |
| Styling | One hand-written stylesheet, [global.css](../frontend/src/styles/global.css) | Follows the OS light/dark setting (`prefers-color-scheme`), honours `prefers-reduced-motion`, responsive breakpoints at 1080 px and 900 px. ⚠️ No manual theme toggle |
| Lint | oxlint | |
| E2E | Playwright 1.66 (local Chrome) + otpauth | [e2e/](../frontend/e2e) |

---

## 2. Folder map

```
src/
├── main.tsx              providers: QueryClient → Router → Toasts → AuthProvider → App
├── App.tsx               route table
├── lib/
│   ├── api.ts            axios client, token memory, CSRF, single-flight refresh, errorMessage()
│   ├── nav.ts            safeNext() open-redirect guard
│   ├── types.ts          API types: Me, LoginResult, Role, Member, Invitation, ApiKey, AuditLog, Session, Tenant…
│   └── format.ts         date/relative-time helpers
├── auth/
│   ├── AuthContext.tsx   session state + actions + can() + <Can>
│   └── guards.tsx        RequireAuth, GuestOnly, RequirePermission
├── components/
│   ├── layout/           AuthLayout (sign-in pages), AppLayout (sidebar, org switcher, user menu)
│   └── ui/index.tsx      Button, Field, PasswordField, Alert, Badge, Avatar, OrgMark, Card, EmptyState,
│                         SkeletonRows, PageSpinner, Modal, ConfirmDialog, CopyButton, Dropdown, Toasts
└── pages/
    ├── public/           LandingPage, LoginPage, RegisterPage, EmailFlows (verify, resend, forgot, reset),
    │                     MiscPages (accept invite, unauthorized, 404)
    └── app/              Overview, Members, Roles, ApiKeys, AuditLogs, Settings, Security
```

---

## 3. Routes

From [App.tsx](../frontend/src/App.tsx):

| Path | Guard | Page |
|---|---|---|
| `/` | — | Landing |
| `/login`, `/register` | `GuestOnly` (signed-in users go to `safeNext(next)`) | Login, Register |
| `/verify-email`, `/resend-verification`, `/forgot-password`, `/reset-password` | — | Email flows |
| `/accept-invite` | — (asks you to sign in if needed) | Accept invite |
| `/app` | `RequireAuth` + `AppLayout` | Overview |
| `/app/members` | `RequirePermission memberships:read` | Members |
| `/app/roles` | `RequirePermission roles:read` | Roles |
| `/app/api-keys` | `RequirePermission api_keys:create` | API keys |
| `/app/audit-logs` | `RequirePermission audit_logs:read` | Audit log |
| `/app/settings` | `RequirePermission settings:read` | Organization |
| `/app/security` | (signed in) | Security: sessions, MFA, password |
| `/app/unauthorized` | — | 403 page |
| `/dashboard` | — | redirects to `/app` |
| `*` | — | 404 |

---

## 4. The API client ([lib/api.ts](../frontend/src/lib/api.ts))

| Feature | Implementation |
|---|---|
| Base URL | `VITE_API_URL` or `/api/v1` (same origin) |
| Cookies | `withCredentials: true` |
| Cookie transport opt-in | Default header `X-Token-Transport: cookie` |
| Access token | Module variable `accessToken`; `tokenStore.get/set`; never persisted |
| Authorization header | The request interceptor adds `Bearer <token>` if one is present |
| CSRF | For `/auth/refresh` and `/auth/logout`, adds `X-CSRF-Token` from the `csrf_token` cookie |
| Refresh | `refreshAccessToken()`: one shared in-flight promise (single-flight) |
| 401 handling | The response interceptor retries once after a refresh; skips public auth endpoints; calls `onSessionExpired` if the refresh fails |
| Errors | `errorMessage(err)`: network → "Can't reach the server…"; 429 → "Too many attempts. Try again in N min"; FastAPI `detail` string or the first 422 field error |
| Timeout | 20 s |

```
request ─► [req interceptor: Bearer + CSRF] ─► server
   ▲                                            │
   │              401 & not public & not retried│
   └── retry with new token ◄── refreshAccessToken() (shared) ◄┘
                                     │ fails
                                     └─► onSessionExpired() → AuthContext.clear()
```

---

## 5. Session state ([auth/AuthContext.tsx](../frontend/src/auth/AuthContext.tsx))

```
status: "loading" ──(refresh ok + /users/me)──► "authenticated"
          └────────(refresh fails)────────────► "anonymous"
```

| Exposed | Behaviour |
|---|---|
| `me` | `/users/me`: id, name, email, mfa_enabled, current tenant, membership_id, role, **permissions**, all tenants |
| `can(p)` | `me.permissions.includes(p)` |
| `login` | Returns the API's `LoginResult`; calls `acceptTokens` only when authenticated |
| `completeMfa`, `switchTenant` | → `acceptTokens` |
| `acceptTokens` | Store the token → `queryClient.clear()` → `reloadMe()` |
| `logout`, `logoutAll` | API call, then `clear()` in `finally` |
| `<Can permission>` | Renders children only if `can()`. UX only |

---

## 6. Data fetching patterns

- `useQuery({ queryKey: ["members"], queryFn, enabled: can("memberships:read") })`: don't fetch what you can't see.
- `useMutation` + `qc.invalidateQueries({ queryKey: [...] })` after create, update and delete.
- The audit log uses `placeholderData: keepPreviousData` for smooth paging.
- Query keys are **not** tenant-scoped, which is why the cache is cleared whenever the token changes.

---

## 7. Security properties of the frontend

| Property | How |
|---|---|
| No token persistence | Memory only; nothing in local or session storage |
| Refresh token unreachable from JS | HttpOnly cookie set by the API |
| CSRF on cookie endpoints | Double-submit header |
| No open redirects | `safeNext()` |
| No cross-tenant UI leaks | Cache cleared on every new token |
| Secrets shown once | The API key dialog ("Copy this key now… will never be shown again"), recovery codes dialog |
| Strict CSP in the Docker build | [nginx.conf](../frontend/nginx.conf): `default-src 'self'`, `script-src 'self'`, `connect-src 'self'`, `frame-ancestors 'none'`; `style-src` also allows `'unsafe-inline'` |
| Not a security boundary | Every check is repeated by the API |

---

## 8. UX details worth knowing

- The login page is a state machine: credentials → (tenant choice | MFA code or recovery code) → app.
- An unverified login (403) shows a "Resend verification email" link.
- 429 errors show a human message with the minutes to wait (from `Retry-After`).
- The org switcher lives in the top bar; switching shows a toast and resets to `/app`.
- Mobile: the sidebar collapses behind a scrim (covered by a Playwright test).
- Skeleton rows, empty states and confirm dialogs for destructive actions (revoke, remove, sign out everywhere).

---

## 9. Running and building

```bash
cd frontend
npm install
npm run dev          # http://localhost:5173 (proxy → http://localhost:8000; override with VITE_API_PROXY_TARGET)
npm run typecheck    # tsc -b
npm run lint         # oxlint
npm run build        # tsc -b && vite build → dist/
npx playwright test  # E2E; needs the API, Vite (127.0.0.1:5173) and Mailpit running
```

In Docker, the multi-stage [Dockerfile](../frontend/Dockerfile) builds `dist/` and serves it from
`nginx-unprivileged` on port 8080, with `/api` proxied to `backend:8000`. See the README's "How to run it".
