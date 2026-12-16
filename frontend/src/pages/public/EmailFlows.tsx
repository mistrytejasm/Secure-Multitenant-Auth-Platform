import { CheckCircle2, KeyRound, Loader2, MailQuestion, XCircle } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { AuthLayout } from "../../components/layout/AuthLayout";
import { Alert, Button, Field, PasswordField } from "../../components/ui";
import { api, errorMessage } from "../../lib/api";
import { passwordScore } from "../../lib/format";

function StatusIcon({ kind }: { kind: "ok" | "fail" | "busy" | "mail" | "key" }) {
  const map = {
    ok: { Icon: CheckCircle2, bg: "var(--success-soft)", fg: "var(--success)" },
    fail: { Icon: XCircle, bg: "var(--danger-soft)", fg: "var(--danger)" },
    busy: { Icon: Loader2, bg: "var(--brand-soft)", fg: "var(--brand-text)" },
    mail: { Icon: MailQuestion, bg: "var(--brand-soft)", fg: "var(--brand-text)" },
    key: { Icon: KeyRound, bg: "var(--brand-soft)", fg: "var(--brand-text)" },
  }[kind];
  return (
    <div className="status-icon" style={{ background: map.bg, color: map.fg }}>
      <map.Icon size={28} style={kind === "busy" ? { animation: "spin 1s linear infinite" } : undefined} />
    </div>
  );
}

/* ------------------------------------------------------------ verify email */
export function VerifyEmailPage() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  const [state, setState] = useState<"busy" | "ok" | "fail">(token ? "busy" : "fail");
  const [message, setMessage] = useState(token ? "" : "This verification link is incomplete.");
  const ran = useRef(false);

  useEffect(() => {
    if (!token || ran.current) return; // single-use token: never submit twice (StrictMode)
    ran.current = true;
    api
      .post("/auth/verify-email", { token })
      .then(() => setState("ok"))
      .catch((e) => {
        setState("fail");
        setMessage(errorMessage(e));
      });
  }, [token]);

  return (
    <AuthLayout>
      <div className="fade-in">
        <StatusIcon kind={state} />
        {state === "busy" && (
          <>
            <h1>Verifying your email…</h1>
            <p className="subtitle">One moment.</p>
          </>
        )}
        {state === "ok" && (
          <>
            <h1>Email verified</h1>
            <p className="subtitle">Your account is active. Sign in to get started.</p>
            <Link to="/login" className="btn btn-primary btn-lg btn-block">
              Continue to sign in
            </Link>
          </>
        )}
        {state === "fail" && (
          <>
            <h1>Link not valid</h1>
            <p className="subtitle">{message} Verification links expire after 30 minutes and work only once.</p>
            <Link to="/resend-verification" className="btn btn-primary btn-lg btn-block">
              Send a new link
            </Link>
          </>
        )}
      </div>
    </AuthLayout>
  );
}

/* -------------------------------------------------- generic "email me" form */
function EmailRequestPage({
  title,
  subtitle,
  endpoint,
  cta,
}: {
  title: string;
  subtitle: string;
  endpoint: string;
  cta: string;
}) {
  const [params] = useSearchParams();
  const [email, setEmail] = useState(params.get("email") ?? "");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState("");
  const [error, setError] = useState("");

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const { data } = await api.post<{ message: string }>(endpoint, { email });
      setSent(data.message);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthLayout>
      <StatusIcon kind="mail" />
      <h1>{title}</h1>
      <p className="subtitle">{subtitle}</p>
      <form className="form-stack" onSubmit={onSubmit}>
        {sent && <Alert kind="success">{sent}</Alert>}
        {error && <Alert>{error}</Alert>}
        <Field label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" autoFocus required />
        <Button type="submit" size="lg" block loading={busy} disabled={!/\S+@\S+\.\S+/.test(email)}>
          {sent ? "Send again" : cta}
        </Button>
      </form>
      <p className="auth-foot">
        <Link to="/login">Back to sign in</Link>
      </p>
    </AuthLayout>
  );
}

export const ResendVerificationPage = () => (
  <EmailRequestPage
    title="Resend verification"
    subtitle="We'll email you a fresh verification link. Older links stop working."
    endpoint="/auth/resend-verification"
    cta="Send verification link"
  />
);

export const ForgotPasswordPage = () => (
  <EmailRequestPage
    title="Reset your password"
    subtitle="Enter your account email and we'll send you a secure reset link."
    endpoint="/auth/forgot-password"
    cta="Send reset link"
  />
);

/* ----------------------------------------------------------- reset password */
export function ResetPasswordPage() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  const navigate = useNavigate();
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(token ? "" : "This reset link is incomplete. Request a new one.");
  const [done, setDone] = useState(false);

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api.post("/auth/reset-password", { token, new_password: password });
      setDone(true);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  if (done)
    return (
      <AuthLayout>
        <div className="fade-in">
          <StatusIcon kind="ok" />
          <h1>Password updated</h1>
          <p className="subtitle">For your security, every device has been signed out. Sign in with your new password.</p>
          <Button size="lg" block onClick={() => navigate("/login")}>
            Sign in
          </Button>
        </div>
      </AuthLayout>
    );

  return (
    <AuthLayout>
      <StatusIcon kind="key" />
      <h1>Choose a new password</h1>
      <p className="subtitle">Make it long and unique. All of your sessions will be signed out.</p>
      <form className="form-stack" onSubmit={onSubmit}>
        {error && (
          <Alert>
            {error} <Link to="/forgot-password">Request a new link</Link>
          </Alert>
        )}
        <PasswordField label="New password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} showStrength autoFocus />
        <PasswordField
          label="Confirm new password"
          autoComplete="new-password"
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
          error={confirm && confirm !== password ? "Passwords don't match" : undefined}
        />
        <Button type="submit" size="lg" block loading={busy} disabled={!token || !passwordScore(password).ok || password !== confirm}>
          Update password
        </Button>
      </form>
    </AuthLayout>
  );
}
