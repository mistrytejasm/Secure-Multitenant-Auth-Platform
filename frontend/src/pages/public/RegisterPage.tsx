import { ArrowRight, MailCheck } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { AuthLayout } from "../../components/layout/AuthLayout";
import { Alert, Button, Field, PasswordField } from "../../components/ui";
import { api, errorMessage } from "../../lib/api";
import { passwordScore } from "../../lib/format";

export function RegisterPage() {
  const [form, setForm] = useState({ name: "", email: "", company_name: "", password: "" });
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  const strong = passwordScore(form.password).ok;
  const mismatch = confirm.length > 0 && confirm !== form.password;
  const valid =
    form.name.trim().length >= 2 && /\S+@\S+\.\S+/.test(form.email) && form.company_name.trim().length >= 2 && strong && confirm === form.password;

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      await api.post("/auth/register", form);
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
          <div className="status-icon" style={{ background: "var(--success-soft)", color: "var(--success)" }}>
            <MailCheck size={28} />
          </div>
          <h1>Check your inbox</h1>
          <p className="subtitle">
            We sent a verification link to <b>{form.email}</b>. It expires in 30 minutes.
          </p>
          {import.meta.env.DEV && (
            <Alert kind="info">
              Local development: emails are captured by Mailpit at{" "}
              <a href="http://localhost:8025" target="_blank" rel="noreferrer">
                localhost:8025
              </a>
              .
            </Alert>
          )}
          <div className="row" style={{ marginTop: 22 }}>
            <Link to="/login" className="btn btn-primary">
              Go to sign in
            </Link>
            <Link to={`/resend-verification?email=${encodeURIComponent(form.email)}`} className="btn btn-ghost">
              Resend email
            </Link>
          </div>
        </div>
      </AuthLayout>
    );

  return (
    <AuthLayout>
      <h1>Create your organization</h1>
      <p className="subtitle">You'll be its first administrator. It takes under a minute.</p>
      <form className="form-stack" onSubmit={onSubmit} noValidate>
        {error && <Alert>{error}</Alert>}
        <div className="form-row">
          <Field label="Full name" autoComplete="name" value={form.name} onChange={set("name")} placeholder="Ada Lovelace" autoFocus />
          <Field label="Organization" autoComplete="organization" value={form.company_name} onChange={set("company_name")} placeholder="Acme Inc." />
        </div>
        <Field label="Work email" type="email" autoComplete="email" value={form.email} onChange={set("email")} placeholder="you@company.com" />
        <PasswordField autoComplete="new-password" value={form.password} onChange={set("password")} showStrength />
        <PasswordField
          label="Confirm password"
          autoComplete="new-password"
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
          error={mismatch ? "Passwords don't match" : undefined}
        />
        <Button type="submit" size="lg" block loading={busy} disabled={!valid}>
          Create organization <ArrowRight size={16} />
        </Button>
      </form>
      <p className="auth-foot">
        Already have an account? <Link to="/login">Sign in</Link>
      </p>
    </AuthLayout>
  );
}
