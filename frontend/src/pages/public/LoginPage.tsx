import axios from "axios";
import { ArrowLeft, ArrowRight, ChevronRight, KeyRound, Smartphone } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import { safeNext } from "../../lib/nav";
import { AuthLayout } from "../../components/layout/AuthLayout";
import { Alert, Button, Field, OrgMark, PasswordField } from "../../components/ui";
import { errorMessage } from "../../lib/api";

type Step =
  | { kind: "credentials" }
  | { kind: "tenant"; tenants: { slug: string; name: string; role: string }[] }
  | { kind: "mfa"; mfaToken: string };

export function LoginPage() {
  const { login, completeMfa } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));

  const [step, setStep] = useState<Step>({ kind: "credentials" });
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [useRecovery, setUseRecovery] = useState(false);
  const [error, setError] = useState<{ text: string; unverified?: boolean } | null>(null);
  const [busy, setBusy] = useState(false);

  const run = async (fn: () => Promise<void>) => {
    setError(null);
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      const unverified = axios.isAxiosError(e) && e.response?.status === 403;
      setError({ text: errorMessage(e), unverified });
    } finally {
      setBusy(false);
    }
  };

  const attempt = (tenantSlug?: string) =>
    run(async () => {
      const result = await login(email, password, tenantSlug);
      if (result.status === "authenticated") navigate(next, { replace: true });
      else if (result.status === "mfa_required") {
        setCode("");
        setStep({ kind: "mfa", mfaToken: result.mfa_token });
      } else setStep({ kind: "tenant", tenants: result.tenants });
    });

  const onCredentials = (e: FormEvent) => {
    e.preventDefault();
    attempt();
  };

  const onMfa = (e: FormEvent) => {
    e.preventDefault();
    if (step.kind !== "mfa") return;
    run(async () => {
      await completeMfa(step.mfaToken, useRecovery ? { recovery_code: code.trim() } : { code: code.replace(/\s/g, "") });
      navigate(next, { replace: true });
    });
  };

  return (
    <AuthLayout>
      {step.kind === "credentials" && (
        <>
          <h1>Welcome back</h1>
          <p className="subtitle">Sign in to your organization.</p>
          <form className="form-stack" onSubmit={onCredentials} noValidate>
            {error && (
              <Alert>
                {error.text}
                {error.unverified && (
                  <>
                    {" "}
                    <Link to={`/resend-verification?email=${encodeURIComponent(email)}`}>Resend verification email</Link>
                  </>
                )}
              </Alert>
            )}
            <Field
              label="Work email"
              type="email"
              autoComplete="username"
              placeholder="you@company.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              autoFocus
            />
            <PasswordField
              autoComplete="current-password"
              placeholder="••••••••••••"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              right={
                <Link to="/forgot-password" className="small">
                  Forgot password?
                </Link>
              }
            />
            <Button type="submit" size="lg" block loading={busy} disabled={!email || !password}>
              Sign in <ArrowRight size={16} />
            </Button>
          </form>
          <p className="auth-foot">
            New here? <Link to="/register">Create an organization</Link>
          </p>
        </>
      )}

      {step.kind === "tenant" && (
        <div className="fade-in">
          <h1>Choose an organization</h1>
          <p className="subtitle">You're a member of several organizations. Where would you like to go?</p>
          {error && <Alert>{error.text}</Alert>}
          <div className="stack-sm" style={{ marginTop: 12 }}>
            {step.tenants.map((t) => (
              <button key={t.slug} className="tenant-option" disabled={busy} onClick={() => attempt(t.slug)}>
                <OrgMark name={t.name} size={36} />
                <span className="grow">
                  <div style={{ fontWeight: 650 }}>{t.name}</div>
                  <div className="faint small">
                    {t.role} · {t.slug}
                  </div>
                </span>
                {busy ? <span className="spinner" /> : <ChevronRight size={18} className="faint" />}
              </button>
            ))}
          </div>
          <Button variant="ghost" icon={ArrowLeft} style={{ marginTop: 18 }} onClick={() => setStep({ kind: "credentials" })}>
            Use a different account
          </Button>
        </div>
      )}

      {step.kind === "mfa" && (
        <form className="form-stack fade-in" onSubmit={onMfa}>
          <div className="status-icon" style={{ background: "var(--brand-soft)", color: "var(--brand-text)" }}>
            {useRecovery ? <KeyRound size={26} /> : <Smartphone size={26} />}
          </div>
          <div>
            <h1>Two-factor authentication</h1>
            <p className="subtitle" style={{ marginBottom: 0 }}>
              {useRecovery
                ? "Enter one of your single-use recovery codes."
                : "Enter the 6-digit code from your authenticator app."}
            </p>
          </div>
          {error && <Alert>{error.text}</Alert>}
          {useRecovery ? (
            <Field
              label="Recovery code"
              placeholder="xxxxxxxx-xxxxxxxx"
              value={code}
              onChange={(e) => setCode(e.target.value)}
              className="mono"
              autoFocus
              autoComplete="one-time-code"
            />
          ) : (
            <input
              className="input otp-input"
              inputMode="numeric"
              autoComplete="one-time-code"
              placeholder="000000"
              maxLength={6}
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
              autoFocus
              aria-label="Authentication code"
            />
          )}
          <Button type="submit" size="lg" block loading={busy} disabled={useRecovery ? code.length < 8 : code.length !== 6}>
            Verify and sign in
          </Button>
          <div className="row-between">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              icon={ArrowLeft}
              onClick={() => {
                setStep({ kind: "credentials" });
                setError(null);
              }}
            >
              Back
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => {
                setUseRecovery((v) => !v);
                setCode("");
                setError(null);
              }}
            >
              {useRecovery ? "Use authenticator app" : "Use a recovery code"}
            </Button>
          </div>
        </form>
      )}
    </AuthLayout>
  );
}
