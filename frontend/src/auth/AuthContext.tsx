import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, refreshAccessToken, setSessionExpiredHandler, tokenStore } from "../lib/api";
import type { LoginResult, Me } from "../lib/types";

type Status = "loading" | "authenticated" | "anonymous";

type AuthContextValue = {
  status: Status;
  me: Me | null;
  can: (permission: string) => boolean;
  login: (email: string, password: string, tenantSlug?: string) => Promise<LoginResult>;
  completeMfa: (mfaToken: string, code: { code?: string; recovery_code?: string }) => Promise<void>;
  switchTenant: (slug: string) => Promise<void>;
  acceptTokens: (accessToken: string) => Promise<void>;
  reloadMe: () => Promise<void>;
  logout: () => Promise<void>;
  logoutAll: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>("loading");
  const [me, setMe] = useState<Me | null>(null);
  const queryClient = useQueryClient();

  const clear = useCallback(() => {
    tokenStore.set(null);
    setMe(null);
    setStatus("anonymous");
    queryClient.clear();
  }, [queryClient]);

  const reloadMe = useCallback(async () => {
    const { data } = await api.get<Me>("/users/me");
    setMe(data);
    setStatus("authenticated");
  }, []);

  const acceptTokens = useCallback(
    async (accessToken: string) => {
      tokenStore.set(accessToken);
      queryClient.clear(); // never show the previous tenant's cached data
      await reloadMe();
    },
    [queryClient, reloadMe],
  );

  // Restore the session on page load from the HttpOnly refresh cookie.
  useEffect(() => {
    setSessionExpiredHandler(clear);
    let cancelled = false;
    (async () => {
      const token = await refreshAccessToken();
      if (cancelled) return;
      if (!token) return setStatus("anonymous");
      try {
        await reloadMe();
      } catch {
        if (!cancelled) clear();
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [clear, reloadMe]);

  const login = useCallback(
    async (email: string, password: string, tenantSlug?: string) => {
      const { data } = await api.post<LoginResult>("/auth/login", {
        email,
        password,
        ...(tenantSlug ? { tenant_slug: tenantSlug } : {}),
      });
      if (data.status === "authenticated") await acceptTokens(data.access_token);
      return data;
    },
    [acceptTokens],
  );

  const completeMfa = useCallback(
    async (mfaToken: string, code: { code?: string; recovery_code?: string }) => {
      const { data } = await api.post<{ access_token: string }>("/auth/login/mfa", { mfa_token: mfaToken, ...code });
      await acceptTokens(data.access_token);
    },
    [acceptTokens],
  );

  const switchTenant = useCallback(
    async (slug: string) => {
      const { data } = await api.post<{ access_token: string }>("/auth/switch-tenant", { tenant_slug: slug });
      await acceptTokens(data.access_token);
    },
    [acceptTokens],
  );

  const logout = useCallback(async () => {
    try {
      await api.post("/auth/logout");
    } finally {
      clear();
    }
  }, [clear]);

  const logoutAll = useCallback(async () => {
    try {
      await api.post("/auth/logout-all");
    } finally {
      clear();
    }
  }, [clear]);

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      me,
      can: (p: string) => !!me?.permissions.includes(p),
      login,
      completeMfa,
      switchTenant,
      acceptTokens,
      reloadMe,
      logout,
      logoutAll,
    }),
    [status, me, login, completeMfa, switchTenant, acceptTokens, reloadMe, logout, logoutAll],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}

/** Hides children unless the user holds the permission (UX only - the API enforces it). */
export function Can({ permission, children }: { permission: string; children: ReactNode }) {
  const { can } = useAuth();
  return can(permission) ? <>{children}</> : null;
}
