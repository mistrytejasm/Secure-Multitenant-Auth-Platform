import axios, { AxiosError, type AxiosRequestConfig } from "axios";

/**
 * Centralised API client.
 *
 * - Access token lives only in memory (never localStorage/sessionStorage).
 * - Refresh token lives in an HttpOnly SameSite=Strict cookie set by the API
 *   (we opt in with `X-Token-Transport: cookie`), so JS can never read it.
 * - Cookie-based refresh/logout send the double-submit CSRF token.
 * - 401s trigger ONE shared ("single-flight") refresh; concurrent requests wait
 *   for it instead of racing and tripping refresh-token reuse detection.
 */

export const API_BASE = import.meta.env.VITE_API_URL ?? "/api/v1";

let accessToken: string | null = null;
let refreshInFlight: Promise<string | null> | null = null;
let onSessionExpired: (() => void) | null = null;

export const tokenStore = {
  get: () => accessToken,
  set: (t: string | null) => {
    accessToken = t;
  },
};

export function setSessionExpiredHandler(fn: () => void) {
  onSessionExpired = fn;
}

function csrfToken(): string {
  const m = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

export const api = axios.create({
  baseURL: API_BASE,
  withCredentials: true,
  headers: { "Content-Type": "application/json", "X-Token-Transport": "cookie" },
  timeout: 20000,
});

api.interceptors.request.use((config) => {
  if (accessToken && !config.headers.Authorization) {
    config.headers.Authorization = `Bearer ${accessToken}`;
  }
  if (config.url?.startsWith("/auth/refresh") || config.url?.startsWith("/auth/logout")) {
    config.headers["X-CSRF-Token"] = csrfToken();
  }
  return config;
});

/** Rotate the session using the HttpOnly cookie. Shared by all callers. */
export function refreshAccessToken(): Promise<string | null> {
  if (!refreshInFlight) {
    refreshInFlight = api
      .post<{ access_token: string }>("/auth/refresh", undefined, { _skipAuthRetry: true } as AxiosRequestConfig)
      .then((r) => {
        accessToken = r.data.access_token;
        return accessToken;
      })
      .catch(() => {
        accessToken = null;
        return null;
      })
      .finally(() => {
        refreshInFlight = null;
      });
  }
  return refreshInFlight;
}

// Endpoints whose 401 means "bad credentials", not "access token expired".
const PUBLIC_AUTH = [
  "/auth/login",
  "/auth/refresh",
  "/auth/register",
  "/auth/verify-email",
  "/auth/resend-verification",
  "/auth/forgot-password",
  "/auth/reset-password",
  "/auth/logout",
];

type RetryConfig =AxiosRequestConfig & { _retried?: boolean; _skipAuthRetry?: boolean };

api.interceptors.response.use(
  (r) => r,
  async (error: AxiosError) => {
    const original = error.config as RetryConfig | undefined;
    const url = original?.url ?? "";
    const isPublicAuthCall = PUBLIC_AUTH.some((p) => url === p || url.startsWith(`${p}/`));
    if (
      error.response?.status === 401 &&
      original &&
      !original._retried &&
      !original._skipAuthRetry &&
      !isPublicAuthCall
    ) {
      original._retried = true;
      const token = await refreshAccessToken();
      if (token) {
        original.headers = { ...original.headers, Authorization: `Bearer ${token}` };
        return api(original);
      }
      onSessionExpired?.();
    }
    return Promise.reject(error);
  },
);

/** Human-readable message from any API error (FastAPI `detail` aware). */
export function errorMessage(err: unknown, fallback = "Something went wrong. Please try again."): string {
  if (axios.isAxiosError(err)) {
    if (!err.response) return "Can't reach the server. Check your connection.";
    if (err.response.status === 429) {
      const retry = err.response.headers["retry-after"];
      return `Too many attempts. Try again${retry ? ` in ${Math.ceil(Number(retry) / 60)} min` : " later"}.`;
    }
    const detail = (err.response.data as { detail?: unknown })?.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail) && detail.length) {
      const first = detail[0] as { msg?: string; loc?: string[] };
      const field = first.loc?.[first.loc.length - 1];
      const msg = (first.msg ?? "").replace(/^Value error, /, "");
      return field && field !== "body" ? `${prettyField(field)}: ${msg}` : msg;
    }
  }
  return fallback;
}

function prettyField(f: string) {
  return f.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}
