import {
  ArrowRight,
  Building2,
  Compass,
  Fingerprint,
  Lock,
  MailPlus,
  ScrollText,
  ShieldCheck,
  ShieldHalf,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import { AuthLayout, BrandMark } from "../../components/layout/AuthLayout";
import { Alert, Button, PageSpinner } from "../../components/ui";
import { api, errorMessage } from "../../lib/api";

/* ------------------------------------------------------------------ landing */
const FEATURES = [
  { icon: Building2, title: "Organizations", text: "Users can belong to many orgs with a different role in each." },
  { icon: ShieldHalf, title: "Fine-grained RBAC", text: "Custom roles from 17 permissions, with escalation guards." },
  { icon: Fingerprint, title: "MFA & sessions", text: "TOTP, recovery codes, rotating refresh tokens, device list." },
  { icon: ScrollText, title: "Audit trail", text: "Every sensitive action is recorded per organization." },
];

export function LandingPage() {
  const { status } = useAuth();
  return (
    <div className="hero">
      <nav className="hero-nav">
        <BrandMark />
        <div className="row">
          {status === "authenticated" ? (
            <Link to="/app" className="btn btn-primary">
              Open dashboard
            </Link>
          ) : (
            <>
              <Link to="/login" className="btn btn-ghost">
                Sign in
              </Link>
              <Link to="/register" className="btn btn-primary">
                Get started
              </Link>
            </>
          )}
        </div>
      </nav>
      <section className="hero-body">
        <div className="fade-in">
          <span className="badge badge-brand">
            <Lock size={12} /> Secure by default
          </span>
          <h1>
            Authentication & authorization <span className="gradient-text">for every tenant</span>
          </h1>
          <p className="lead">
            Sign-up, email verification, MFA, organizations, roles, invitations, API keys and audit logs, with tenant isolation enforced all the way down to the database.
          </p>
          <div className="row" style={{ justifyContent: "center", marginTop: 28 }}>
            <Link to="/register" className="btn btn-primary btn-lg">
              Create an organization <ArrowRight size={16} />
            </Link>
            <Link to="/login" className="btn btn-secondary btn-lg">
              Sign in
            </Link>
          </div>
          <div className="hero-cards">
            {FEATURES.map(({ icon: Icon, title, text }) => (
              <div className="card" key={title}>
                <div className="empty-icon" style={{ margin: 0, width: 38, height: 38, borderRadius: 10, display: "grid", placeItems: "center", background: "var(--brand-soft)", color: "var(--brand-text)" }}>
                  <Icon size={18} />
                </div>
                <h4>{title}</h4>
                <p>{text}</p>
              </div>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}

/* ------------------------------------------------------------ accept invite */
export function AcceptInvitePage() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  const { status, me, switchTenant, reloadMe } = useAuth();
  const navigate = useNavigate();
  const [state, setState] = useState<"idle" | "busy" | "done" | "error">("idle");
  const [message, setMessage] = useState("");
  const [joinedSlug, setJoinedSlug] = useState("");
  const ran = useRef(false);

  useEffect(() => {
    if (status !== "authenticated" || !token || ran.current) return;
    ran.current = true;
    setState("busy");
    api
      .post<{ message: string; tenant_slug: string }>("/invitations/accept", { token })
      .then(async ({ data }) => {
        setMessage(data.message);
        setJoinedSlug(data.tenant_slug);
        setState("done");
        await reloadMe();
      })
      .catch((e) => {
        setMessage(errorMessage(e));
        setState("error");
      });
  }, [status, token, reloadMe]);

  if (status === "loading") return <PageSpinner />;

  const next = encodeURIComponent(`/accept-invite?token=${token}`);
  return (
    <AuthLayout>
      <div className="status-icon" style={{ background: "var(--brand-soft)", color: "var(--brand-text)" }}>
        <MailPlus size={28} />
      </div>
      <h1>Join an organization</h1>
      {!token && <p className="subtitle">This invitation link is incomplete.</p>}
      {token && status === "anonymous" && (
        <>
          <p className="subtitle">Sign in with the email address the invitation was sent to. New here? Create an account first.</p>
          <div className="row">
            <Link className="btn btn-primary" to={`/login?next=${next}`}>
              Sign in to accept
            </Link>
            <Link className="btn btn-secondary" to="/register">
              Create account
            </Link>
          </div>
        </>
      )}
      {state === "busy" && <p className="subtitle">Accepting invitation…</p>}
      {state === "error" && (
        <div className="form-stack" style={{ marginTop: 12 }}>
          <Alert>{message}</Alert>
          <p className="muted small">Signed in as {me?.email}. Invitations only work for the address they were sent to.</p>
          <Link className="btn btn-secondary" to="/app">
            Go to dashboard
          </Link>
        </div>
      )}
      {state === "done" && (
        <div className="form-stack" style={{ marginTop: 12 }}>
          <Alert kind="success">{message}</Alert>
          <Button
            size="lg"
            onClick={async () => {
              if (joinedSlug && joinedSlug !== me?.tenant.slug) await switchTenant(joinedSlug);
              navigate("/app");
            }}
          >
            Open {joinedSlug ? "the organization" : "dashboard"}
          </Button>
        </div>
      )}
    </AuthLayout>
  );
}

/* ---------------------------------------------------------- 404 / 403 pages */
export function NotFoundPage() {
  return (
    <AuthLayout>
      <div className="status-icon" style={{ background: "var(--brand-soft)", color: "var(--brand-text)" }}>
        <Compass size={28} />
      </div>
      <h1>Page not found</h1>
      <p className="subtitle">The page you're looking for doesn't exist or has moved.</p>
      <Link to="/" className="btn btn-primary">
        Go home
      </Link>
    </AuthLayout>
  );
}

export function UnauthorizedPage() {
  return (
    <div className="card fade-in" style={{ maxWidth: 520, margin: "40px auto" }}>
      <div className="empty">
        <div className="empty-icon" style={{ background: "var(--warning-soft)", color: "var(--warning)" }}>
          <ShieldCheck size={22} />
        </div>
        <h4>You don't have access to this page</h4>
        <p className="small">Your role in this organization doesn't include the required permission. Ask an administrator if you need it.</p>
        <Link to="/app" className="btn btn-secondary" style={{ marginTop: 14 }}>
          Back to overview
        </Link>
      </div>
    </div>
  );
}

