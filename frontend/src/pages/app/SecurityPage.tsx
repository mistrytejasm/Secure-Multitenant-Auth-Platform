import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, KeyRound, LogOut, Monitor, ShieldCheck, ShieldOff, Smartphone } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import { Alert, Badge, Button, Card, ConfirmDialog, CopyButton, Field, Modal, PasswordField, SkeletonRows, useToast } from "../../components/ui";
import { api, errorMessage } from "../../lib/api";
import { describeAgent, passwordScore, timeAgo } from "../../lib/format";
import type { Session } from "../../lib/types";

export function SecurityPage() {
  return (
    <>
      <div className="page-header">
        <div>
          <h1>Security</h1>
          <p>Manage your password, two-factor authentication and signed-in devices.</p>
        </div>
      </div>
      <div className="stack">
        <MfaCard />
        <PasswordCard />
        <SessionsCard />
      </div>
    </>
  );
}

/* ------------------------------------------------------------- password */
function PasswordCard() {
  const { acceptTokens } = useAuth();
  const toast = useToast();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");

  const change = useMutation({
    mutationFn: async () => (await api.post<{ access_token: string }>("/auth/change-password", { current_password: current, new_password: next })).data,
    onSuccess: async (data) => {
      await acceptTokens(data.access_token);
      setCurrent("");
      setNext("");
      setConfirm("");
      toast({ kind: "success", title: "Password changed", description: "All other sessions were signed out." });
    },
    onError: (e) => setError(errorMessage(e)),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setError("");
    change.mutate();
  };
  const valid = current && passwordScore(next).ok && next === confirm;

  return (
    <Card
      title="Password"
      description="Changing your password signs out every other device."
      footer={
        <Button onClick={submit} loading={change.isPending} disabled={!valid}>
          Update password
        </Button>
      }
    >
      <form className="form-stack" onSubmit={submit} style={{ maxWidth: 520 }}>
        {error && <Alert>{error}</Alert>}
        <PasswordField label="Current password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
        <PasswordField label="New password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} showStrength />
        <PasswordField
          label="Confirm new password"
          autoComplete="new-password"
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
          error={confirm && confirm !== next ? "Passwords don't match" : undefined}
        />
        <button type="submit" hidden />
      </form>
    </Card>
  );
}

/* ------------------------------------------------------------------ MFA */
function MfaCard() {
  const { me, reloadMe } = useAuth();
  const status = useQuery({
    queryKey: ["mfa-status"],
    queryFn: async () => (await api.get<{ enabled: boolean; recovery_codes_remaining: number }>("/mfa/status")).data,
  });
  const [mode, setMode] = useState<"setup" | "disable" | "regen" | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  const qc = useQueryClient();
  const enabled = status.data?.enabled ?? me?.mfa_enabled;

  const done = async (newCodes?: string[]) => {
    setMode(null);
    if (newCodes) setCodes(newCodes);
    await qc.invalidateQueries({ queryKey: ["mfa-status"] });
    await reloadMe();
  };

  return (
    <Card
      title={
        <span className="row">
          Two-factor authentication
          {enabled ? (
            <Badge tone="success" dot>
              Enabled
            </Badge>
          ) : (
            <Badge tone="warning" dot>
              Off
            </Badge>
          )}
        </span>
      }
      description="Require a code from an authenticator app (Google Authenticator, 1Password, Authy…) when signing in."
    >
      {status.isLoading ? (
        <SkeletonRows rows={1} cols={2} />
      ) : enabled ? (
        <div className="row-between" style={{ flexWrap: "wrap" }}>
          <div className="row">
            <div className="empty-icon" style={{ margin: 0, width: 40, height: 40, borderRadius: 12, display: "grid", placeItems: "center", background: "var(--success-soft)", color: "var(--success)" }}>
              <ShieldCheck size={20} />
            </div>
            <div>
              <div style={{ fontWeight: 600 }}>Authenticator app</div>
              <div className="faint small">
                {status.data?.recovery_codes_remaining ?? 0} recovery codes remaining
                {(status.data?.recovery_codes_remaining ?? 8) <= 2 && " · consider regenerating"}
              </div>
            </div>
          </div>
          <div className="row">
            <Button variant="secondary" icon={KeyRound} onClick={() => setMode("regen")}>
              New recovery codes
            </Button>
            <Button variant="danger-ghost" icon={ShieldOff} onClick={() => setMode("disable")}>
              Disable
            </Button>
          </div>
        </div>
      ) : (
        <div className="row-between" style={{ flexWrap: "wrap" }}>
          <div className="row">
            <div className="empty-icon" style={{ margin: 0, width: 40, height: 40, borderRadius: 12, display: "grid", placeItems: "center" }}>
              <Smartphone size={20} />
            </div>
            <p className="muted" style={{ maxWidth: 520 }}>
              Your account is protected only by your password. Add a second factor to stop attackers even if your password leaks.
            </p>
          </div>
          <Button icon={ShieldCheck} onClick={() => setMode("setup")}>
            Enable two-factor
          </Button>
        </div>
      )}

      {mode === "setup" && <MfaSetupModal onClose={() => setMode(null)} onDone={done} />}
      {(mode === "disable" || mode === "regen") && <MfaConfirmModal mode={mode} onClose={() => setMode(null)} onDone={done} />}
      {codes && <RecoveryCodesModal codes={codes} onClose={() => setCodes(null)} />}
    </Card>
  );
}

function MfaSetupModal({ onClose, onDone }: { onClose: () => void; onDone: (codes: string[]) => void }) {
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const setup = useQuery({
    queryKey: ["mfa-setup"],
    queryFn: async () => (await api.post<{ secret: string; qr_code: string }>("/mfa/setup")).data,
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  });
  const verify = useMutation({
    mutationFn: async () => (await api.post<{ recovery_codes: string[] }>("/mfa/verify-setup", { code })).data,
    onSuccess: (d) => onDone(d.recovery_codes),
    onError: (e) => {
      setError(errorMessage(e));
      setCode("");
    },
  });

  return (
    <Modal
      open
      onClose={onClose}
      title="Set up two-factor authentication"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={() => verify.mutate()} loading={verify.isPending} disabled={code.length !== 6}>
            Verify and enable
          </Button>
        </>
      }
    >
      <div className="steps">
        <span className="on" />
        <span className={code.length === 6 ? "on" : ""} />
      </div>
      {setup.isLoading ? (
        <SkeletonRows rows={3} cols={1} />
      ) : setup.isError ? (
        <Alert>{errorMessage(setup.error)}</Alert>
      ) : (
        <div className="form-stack">
          <div className="row" style={{ alignItems: "flex-start", gap: 18, flexWrap: "wrap" }}>
            <img src={setup.data!.qr_code} alt="QR code for your authenticator app" className="qr" />
            <div style={{ flex: 1, minWidth: 200 }} className="stack-sm">
              <p>
                <b>1.</b> Scan the QR code with your authenticator app.
              </p>
              <p className="faint small">Can't scan? Enter this key manually:</p>
              <div className="secret-box">
                <span style={{ flex: 1 }}>{setup.data!.secret.replace(/(.{4})/g, "$1 ").trim()}</span>
                <CopyButton value={setup.data!.secret} />
              </div>
            </div>
          </div>
          <div>
            <p style={{ marginBottom: 8 }}>
              <b>2.</b> Enter the 6-digit code it shows.
            </p>
            {error && <Alert>{error}</Alert>}
            <input
              className="input otp-input"
              style={{ marginTop: error ? 10 : 0 }}
              inputMode="numeric"
              autoComplete="one-time-code"
              placeholder="000000"
              maxLength={6}
              value={code}
              autoFocus
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
              onKeyDown={(e) => e.key === "Enter" && code.length === 6 && verify.mutate()}
              aria-label="Verification code"
            />
          </div>
        </div>
      )}
    </Modal>
  );
}

function MfaConfirmModal({ mode, onClose, onDone }: { mode: "disable" | "regen"; onClose: () => void; onDone: (codes?: string[]) => void }) {
  const toast = useToast();
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const run = useMutation({
    mutationFn: async () => {
      if (mode === "disable") {
        const body = code.length > 8 ? { password, recovery_code: code } : { password, code };
        await api.post("/mfa/disable", body);
        return undefined;
      }
      return (await api.post<{ recovery_codes: string[] }>("/mfa/recovery-codes", { password, code })).data.recovery_codes;
    },
    onSuccess: (codes) => {
      if (mode === "disable") toast({ kind: "success", title: "Two-factor authentication disabled" });
      onDone(codes);
    },
    onError: (e) => setError(errorMessage(e)),
  });

  return (
    <Modal
      open
      onClose={onClose}
      title={mode === "disable" ? "Disable two-factor authentication" : "Generate new recovery codes"}
      description={mode === "disable" ? "Confirm it's you. Your account will be protected by your password only." : "Your existing recovery codes will stop working."}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button variant={mode === "disable" ? "danger" : "primary"} onClick={() => run.mutate()} loading={run.isPending} disabled={!password || code.length < 6}>
            {mode === "disable" ? "Disable" : "Generate codes"}
          </Button>
        </>
      }
    >
      <div className="form-stack">
        {error && <Alert>{error}</Alert>}
        <PasswordField label="Password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} autoFocus />
        <Field
          label={mode === "disable" ? "Authenticator or recovery code" : "Authenticator code"}
          className="mono"
          value={code}
          onChange={(e) => setCode(e.target.value.trim())}
          placeholder="123456"
          autoComplete="one-time-code"
        />
      </div>
    </Modal>
  );
}

function RecoveryCodesModal({ codes, onClose }: { codes: string[]; onClose: () => void }) {
  const download = () => {
    const blob = new Blob([`Sentinel recovery codes\n\n${codes.join("\n")}\n\nEach code works once.\n`], { type: "text/plain" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "sentinel-recovery-codes.txt";
    a.click();
    URL.revokeObjectURL(a.href);
  };
  return (
    <Modal open onClose={onClose} title="Save your recovery codes" footer={<Button onClick={onClose}>I've saved them</Button>}>
      <div className="form-stack">
        <Alert kind="warning">If you lose your phone, these single-use codes are the only way back into your account. They won't be shown again.</Alert>
        <div className="codes">
          {codes.map((c) => (
            <span key={c}>{c}</span>
          ))}
        </div>
        <div className="row">
          <CopyButton value={codes.join("\n")} label="Copy all" />
          <Button variant="secondary" size="sm" icon={Download} onClick={download}>
            Download .txt
          </Button>
        </div>
      </div>
    </Modal>
  );
}

/* ------------------------------------------------------------- sessions */
function SessionsCard() {
  const { logoutAll } = useAuth();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const [confirmAll, setConfirmAll] = useState(false);
  const sessions = useQuery({ queryKey: ["sessions"], queryFn: async () => (await api.get<Session[]>("/auth/sessions")).data });

  const revoke = useMutation({
    mutationFn: (id: string) => api.delete(`/auth/sessions/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["sessions"] });
      toast({ kind: "success", title: "Session signed out" });
    },
    onError: (e) => toast({ kind: "error", title: "Couldn't sign out session", description: errorMessage(e) }),
  });

  return (
    <Card
      flush
      title="Active sessions"
      description="Devices currently signed in to your account, across all organizations."
      actions={
        <Button variant="danger-ghost" size="sm" icon={LogOut} onClick={() => setConfirmAll(true)}>
          Sign out everywhere
        </Button>
      }
    >
      {sessions.isLoading ? (
        <SkeletonRows rows={3} cols={3} />
      ) : sessions.isError ? (
        <div className="card-body">
          <Alert>{errorMessage(sessions.error)}</Alert>
        </div>
      ) : (
        <div>
          {sessions.data!.map((s) => (
            <div key={s.id} className="row" style={{ padding: "14px 20px", borderBottom: "1px solid var(--border)" }}>
              <div className="empty-icon" style={{ margin: 0, width: 38, height: 38, borderRadius: 10, display: "grid", placeItems: "center", flex: "none" }}>
                <Monitor size={18} />
              </div>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div className="row" style={{ gap: 8 }}>
                  <span style={{ fontWeight: 600 }}>{describeAgent(s.user_agent)}</span>
                  {s.current && (
                    <Badge tone="success" dot>
                      This device
                    </Badge>
                  )}
                </div>
                <div className="faint small">
                  {s.tenant_name} · {s.ip_address ?? "unknown IP"} · active {timeAgo(s.last_active_at)}
                </div>
              </div>
              {!s.current && (
                <Button variant="secondary" size="sm" onClick={() => revoke.mutate(s.id)} loading={revoke.isPending && revoke.variables === s.id}>
                  Sign out
                </Button>
              )}
            </div>
          ))}
        </div>
      )}
      <ConfirmDialog
        open={confirmAll}
        title="Sign out of all devices?"
        message="Every session, including this one, will end immediately. You'll need to sign in again."
        confirmLabel="Sign out everywhere"
        onClose={() => setConfirmAll(false)}
        onConfirm={async () => {
          await logoutAll();
          navigate("/login", { replace: true });
        }}
      />
    </Card>
  );
}
