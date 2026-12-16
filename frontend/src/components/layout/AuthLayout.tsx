import { Building2, Fingerprint, KeyRound, ShieldCheck } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";

export function BrandMark({ to = "/" }: { to?: string }) {
  return (
    <Link to={to} className="brand" style={{ color: "inherit", textDecoration: "none" }}>
      <span className="brand-mark">
        <ShieldCheck size={18} />
      </span>
      Sentinel
    </Link>
  );
}

const YEAR = new Date().getFullYear();

const FEATURES = [
  { icon: Building2, title: "Multi-tenant by design", text: "Every request is scoped to one organization, down to PostgreSQL row-level security." },
  { icon: Fingerprint, title: "Phishing-resistant sessions", text: "Rotating refresh tokens in HttpOnly cookies with replay detection." },
  { icon: KeyRound, title: "MFA & API keys", text: "TOTP with recovery codes, and scoped, hashed API keys for machines." },
];

export function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="auth-shell">
      <aside className="auth-aside">
        <div className="brand" style={{ color: "#fff" }}>
          <span className="brand-mark">
            <ShieldCheck size={18} />
          </span>
          Sentinel
        </div>
        <div>
          <h2>Identity and access for teams that take security seriously.</h2>
          <p className="lead">Authentication, organizations, roles and audit trails in one secure platform.</p>
          <div className="feature-list">
            {FEATURES.map(({ icon: Icon, title, text }) => (
              <div className="feature" key={title}>
                <span className="ficon">
                  <Icon size={17} />
                </span>
                <div>
                  <b>{title}</b>
                  <span>{text}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
        <p style={{ color: "#818cf8", fontSize: 12.5 }}>© {YEAR} Sentinel · Secure Multi-Tenant Auth</p>
      </aside>
      <main className="auth-main">
        <div className="auth-card">
          <div className="auth-mobile-brand">
            <BrandMark />
          </div>
          {children}
        </div>
      </main>
    </div>
  );
}
