const PALETTE = ["#6366f1", "#8b5cf6", "#ec4899", "#f97316", "#10b981", "#0ea5e9", "#14b8a6", "#f43f5e"];

export function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]!.toUpperCase())
    .join("");
}

export function colorFor(seed: string): string {
  let h = 0;
  for (let i = 0; i < seed.length; i++) h = (h * 31 + seed.charCodeAt(i)) >>> 0;
  return PALETTE[h % PALETTE.length]!;
}

export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "Never";
  const s = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 0) return inFuture(-s);
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  if (s < 86400 * 30) return `${Math.round(s / 86400)}d ago`;
  return new Date(iso).toLocaleDateString();
}

function inFuture(s: number): string {
  if (s < 3600) return `in ${Math.round(s / 60)}m`;
  if (s < 86400) return `in ${Math.round(s / 3600)}h`;
  return `in ${Math.round(s / 86400)}d`;
}

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function describeAgent(ua: string | null): string {
  if (!ua) return "Unknown device";
  const browser = /Edg\//.test(ua)
    ? "Edge"
    : /Chrome\//.test(ua)
      ? "Chrome"
      : /Firefox\//.test(ua)
        ? "Firefox"
        : /Safari\//.test(ua)
          ? "Safari"
          : /python|httpx|curl/i.test(ua)
            ? "API client"
            : "Browser";
  const os = /Windows/.test(ua)
    ? "Windows"
    : /Mac OS X/.test(ua)
      ? "macOS"
      : /Android/.test(ua)
        ? "Android"
        : /iPhone|iPad/.test(ua)
          ? "iOS"
          : /Linux/.test(ua)
            ? "Linux"
            : "";
  return os ? `${browser} on ${os}` : browser;
}

/** 0-4 strength score mirroring the backend policy. */
export function passwordScore(pw: string): { score: number; label: string; ok: boolean } {
  if (!pw) return { score: 0, label: "", ok: false };
  const classes = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((r) => r.test(pw)).length;
  const uniq = new Set(pw).size;
  const ok = pw.length >= 12 && uniq >= 5 && (classes >= 3 || pw.length >= 16);
  let score = 0;
  if (pw.length >= 8) score++;
  if (pw.length >= 12) score++;
  if (classes >= 3) score++;
  if (pw.length >= 16 && classes >= 3) score++;
  if (!ok) score = Math.min(score, 2);
  return { score, ok, label: ["Too weak", "Weak", "Fair", "Strong", "Excellent"][score]! };
}

export const PERMISSION_GROUPS: { group: string; codes: string[] }[] = [
  { group: "Users", codes: ["users:read", "users:create", "users:update", "users:delete"] },
  { group: "Roles", codes: ["roles:read", "roles:create", "roles:update", "roles:delete"] },
  {
    group: "Members",
    codes: ["memberships:read", "memberships:invite", "memberships:update", "memberships:remove"],
  },
  { group: "Settings", codes: ["settings:read", "settings:update"] },
  { group: "Security", codes: ["audit_logs:read", "api_keys:create", "api_keys:revoke"] },
  { group: "Knowledge", codes: ["knowledge_bases:read", "knowledge_bases:create", "knowledge_bases:manage", "chat:use"] },
  { group: "Documents", codes: ["documents:read", "documents:upload", "documents:delete"] },
  { group: "Usage", codes: ["usage:read"] },
];
