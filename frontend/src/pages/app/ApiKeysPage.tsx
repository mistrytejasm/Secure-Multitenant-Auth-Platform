import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Plus, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { useAuth } from "../../auth/AuthContext";
import { Alert, Badge, Button, Card, ConfirmDialog, CopyButton, EmptyState, Field, Modal, SkeletonRows, useToast } from "../../components/ui";
import { api, errorMessage } from "../../lib/api";
import { dateTime, timeAgo } from "../../lib/format";
import type { ApiKey } from "../../lib/types";

export function ApiKeysPage() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const [createOpen, setCreateOpen] = useState(false);
  const [revoking, setRevoking] = useState<ApiKey | null>(null);
  const keys = useQuery({ queryKey: ["api-keys"], queryFn: async () => (await api.get<ApiKey[]>("/api-keys")).data });

  const revoke = useMutation({
    mutationFn: (id: string) => api.delete(`/api-keys/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["api-keys"] });
      toast({ kind: "success", title: "API key revoked" });
      setRevoking(null);
    },
    onError: (e) => {
      toast({ kind: "error", title: "Couldn't revoke key", description: errorMessage(e) });
      setRevoking(null);
    },
  });

  const status = (k: ApiKey) => {
    if (!k.is_active) return <Badge tone="danger">Revoked</Badge>;
    if (k.expires_at && new Date(k.expires_at) < new Date()) return <Badge tone="warning">Expired</Badge>;
    return (
      <Badge tone="success" dot>
        Active
      </Badge>
    );
  };

  return (
    <>
      <div className="page-header">
        <div>
          <h1>API keys</h1>
          <p>Machine credentials scoped to this organization. Send them in the X-API-Key header.</p>
        </div>
        <Button icon={Plus} onClick={() => setCreateOpen(true)}>
          Create key
        </Button>
      </div>

      <Card flush>
        {keys.isLoading ? (
          <SkeletonRows cols={4} />
        ) : keys.isError ? (
          <div className="card-body">
            <Alert>{errorMessage(keys.error)}</Alert>
          </div>
        ) : keys.data!.length === 0 ? (
          <EmptyState icon={KeyRound} title="No API keys yet" action={<Button icon={Plus} onClick={() => setCreateOpen(true)}>Create your first key</Button>}>
            Keys inherit at most the permissions of the person who created them.
          </EmptyState>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Scopes</th>
                  <th>Status</th>
                  <th className="hide-sm">Last used</th>
                  <th className="hide-sm">Expires</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {keys.data!.map((k) => (
                  <tr key={k.id}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{k.name}</div>
                      <div className="mono faint small">{k.key_prefix}…</div>
                    </td>
                    <td>
                      <div className="chips">
                        {k.scopes.length ? k.scopes.map((s) => <Badge key={s}>{s}</Badge>) : <span className="faint small">none</span>}
                      </div>
                    </td>
                    <td>{status(k)}</td>
                    <td className="hide-sm faint">{timeAgo(k.last_used_at)}</td>
                    <td className="hide-sm faint">{k.expires_at ? dateTime(k.expires_at) : "Never"}</td>
                    <td>
                      <div className="cell-actions">
                        {k.is_active && can("api_keys:revoke") && (
                          <Button variant="danger-ghost" size="sm" onClick={() => setRevoking(k)}>
                            Revoke
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {createOpen && <CreateKeyModal onClose={() => setCreateOpen(false)} />}
      <ConfirmDialog
        open={!!revoking}
        title={`Revoke "${revoking?.name}"?`}
        message="Any integration using this key will stop working immediately. This can't be undone."
        confirmLabel="Revoke key"
        loading={revoke.isPending}
        onClose={() => setRevoking(null)}
        onConfirm={() => revoking && revoke.mutate(revoking.id)}
      />
    </>
  );
}

function CreateKeyModal({ onClose }: { onClose: () => void }) {
  const { me } = useAuth();
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [days, setDays] = useState(90);
  const [scopes, setScopes] = useState<Set<string>>(new Set());
  const [error, setError] = useState("");
  const [created, setCreated] = useState<string | null>(null);

  // Keys can't usefully hold key-management permissions (API keys can't create keys).
  const grantable = (me?.permissions ?? []).filter((p) => !p.startsWith("api_keys:"));

  const create = useMutation({
    mutationFn: async () => (await api.post<{ api_key: string }>("/api-keys", { name, scopes: [...scopes], expires_in_days: days })).data,
    onSuccess: (data) => {
      setCreated(data.api_key);
      qc.invalidateQueries({ queryKey: ["api-keys"] });
    },
    onError: (e) => setError(errorMessage(e)),
  });

  if (created)
    return (
      <Modal
        open
        onClose={onClose}
        title="Your new API key"
        footer={<Button onClick={onClose}>I've stored it safely</Button>}
      >
        <div className="form-stack">
          <Alert kind="warning">
            <b>Copy this key now.</b> For your security it's stored only as a hash and will never be shown again.
          </Alert>
          <div className="secret-box">
            <span style={{ flex: 1 }}>{created}</span>
            <CopyButton value={created} />
          </div>
          <p className="faint small">
            Use it with <code>X-API-Key: {created.slice(0, 16)}…</code>
          </p>
        </div>
      </Modal>
    );

  return (
    <Modal
      open
      onClose={onClose}
      title="Create API key"
      description="Effective access is always limited to your own current permissions."
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={() => create.mutate()} loading={create.isPending} disabled={name.trim().length < 2}>
            Create key
          </Button>
        </>
      }
    >
      <div className="form-stack">
        {error && <Alert>{error}</Alert>}
        <div className="form-row">
          <Field label="Name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. CI pipeline" autoFocus />
          <div className="field">
            <label htmlFor="exp">Expires</label>
            <select id="exp" className="select" value={days} onChange={(e) => setDays(Number(e.target.value))}>
              {[7, 30, 90, 180, 365].map((d) => (
                <option key={d} value={d}>
                  In {d} days
                </option>
              ))}
            </select>
          </div>
        </div>
        <div>
          <div className="label" style={{ marginBottom: 8 }}>
            Scopes ({scopes.size})
          </div>
          {grantable.length === 0 ? (
            <Alert kind="info">
              <ShieldAlert size={14} /> Your role has no permissions to delegate.
            </Alert>
          ) : (
            <div className="grid grid-2" style={{ gap: 8 }}>
              {grantable.map((code) => (
                <label key={code} className={`checkbox ${scopes.has(code) ? "checked" : ""}`}>
                  <input
                    type="checkbox"
                    checked={scopes.has(code)}
                    onChange={() =>
                      setScopes((s) => {
                        const n = new Set(s);
                        if (n.has(code)) n.delete(code);
                        else n.add(code);
                        return n;
                      })
                    }
                  />
                  <span className="mono small">{code}</span>
                </label>
              ))}
            </div>
          )}
        </div>
      </div>
    </Modal>
  );
}
