/** Only allow same-app relative redirects (prevents open redirects via ?next=). */
export function safeNext(raw: string | null, fallback = "/app"): string {
  if (!raw) return fallback;
  try {
    const decoded = decodeURIComponent(raw);
    return decoded.startsWith("/") && !decoded.startsWith("//") && !decoded.includes("\\") ? decoded : fallback;
  } catch {
    return fallback;
  }
}
