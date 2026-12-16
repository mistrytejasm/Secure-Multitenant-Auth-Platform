import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock, Pencil, Plus, ShieldHalf, Trash2 } from "lucide-react";
import { useState } from "react";
import { Can, useAuth } from "../../auth/AuthContext";
import { Alert, Badge, Button, Card, ConfirmDialog, EmptyState, Field, Modal, SkeletonRows, useToast } from "../../components/ui";
import { api, errorMessage } from "../../lib/api";
import { PERMISSION_GROUPS } from "../../lib/format";
import type { Permission, Role } from "../../lib/types";

export function RolesPage() {
  const { can, me } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const [editing, setEditing] = useState<Role | "new" | null>(null);
  const [deleting, setDeleting] = useState<Role | null>(null);

  const roles = useQuery({ queryKey: ["roles"], queryFn: async () => (await api.get<Role[]>("/roles")).data });
  const del = useMutation({
    mutationFn: (id: string) => api.delete(`/roles/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["roles"] });
      toast({ kind: "success", title: "Role deleted" });
      setDeleting(null);
    },
    onError: (e) => {
      toast({ kind: "error", title: "Couldn't delete role", description: errorMessage(e) });
      setDeleting(null);
    },
  });

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Roles & permissions</h1>
          <p>Control what each role in {me?.tenant.name} can do. System roles are locked.</p>
        </div>
        <Can permission="roles:create">
          <Button icon={Plus} onClick={() => setEditing("new")}>
            New role
          </Button>
        </Can>
      </div>

      {roles.isLoading ? (
        <Card flush>
          <SkeletonRows rows={3} />
        </Card>
      ) : roles.isError ? (
        <Alert>{errorMessage(roles.error)}</Alert>
      ) : roles.data!.length === 0 ? (
        <Card>
          <EmptyState icon={ShieldHalf} title="No roles yet" />
        </Card>
      ) : (
        <div className="grid grid-2">
          {roles.data!.map((r) => (
            <Card
              key={r.id}
              title={
                <span className="row">
                  {r.name}
                  {r.is_system && (
                    <Badge>
                      <Lock size={11} /> System
                    </Badge>
                  )}
                  {r.name === me?.role && <Badge tone="brand">Your role</Badge>}
                </span>
              }
              description={r.description || `${r.member_count} member${r.member_count === 1 ? "" : "s"}`}
              actions={
                !r.is_system && (
                  <>
                    {can("roles:update") && (
                      <Button variant="ghost" size="sm" icon={Pencil} onClick={() => setEditing(r)} aria-label={`Edit ${r.name}`} />
                    )}
                    {can("roles:delete") && (
                      <Button variant="danger-ghost" size="sm" icon={Trash2} onClick={() => setDeleting(r)} aria-label={`Delete ${r.name}`} />
                    )}
                  </>
                )
              }
            >
              <div className="stack-sm">
                {PERMISSION_GROUPS.map((g) => {
                  const held = g.codes.filter((c) => r.permissions.includes(c));
                  return (
                    <div key={g.group} className="row" style={{ alignItems: "flex-start" }}>
                      <span className="faint small" style={{ width: 72, flex: "none", paddingTop: 2 }}>
                        {g.group}
                      </span>
                      <div className="chips">
                        {held.length ? (
                          held.map((c) => (
                            <Badge key={c} tone="brand">
                              {c.split(":")[1]}
                            </Badge>
                          ))
                        ) : (
                          <span className="faint small">—</span>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
              <p className="faint small" style={{ marginTop: 14 }}>
                {r.permissions.length} permissions · {r.member_count} member{r.member_count === 1 ? "" : "s"}
              </p>
            </Card>
          ))}
        </div>
      )}

      {editing && <RoleEditor role={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
      <ConfirmDialog
        open={!!deleting}
        title={`Delete "${deleting?.name}"?`}
        message="Roles that are still assigned to members can't be deleted. Reassign those members first."
        confirmLabel="Delete role"
        loading={del.isPending}
        onClose={() => setDeleting(null)}
        onConfirm={() => deleting && del.mutate(deleting.id)}
      />
    </>
  );
}

function RoleEditor({ role, onClose }: { role: Role | null; onClose: () => void }) {
  const { me } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState(role?.name ?? "");
  const [description, setDescription] = useState(role?.description ?? "");
  const [selected, setSelected] = useState<Set<string>>(new Set(role?.permissions ?? []));
  const [error, setError] = useState("");
  const perms = useQuery({ queryKey: ["permissions"], queryFn: async () => (await api.get<Permission[]>("/permissions")).data });
  const describe = (code: string) => perms.data?.find((p) => p.code === code)?.description ?? code;

  const save = useMutation({
    mutationFn: () => {
      const body = { name, description: description || null, permission_codes: [...selected] };
      return role ? api.patch(`/roles/${role.id}`, body) : api.post("/roles", body);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["roles"] });
      toast({ kind: "success", title: role ? "Role updated" : "Role created" });
      onClose();
    },
    onError: (e) => setError(errorMessage(e)),
  });

  const toggle = (code: string) =>
    setSelected((s) => {
      const n = new Set(s);
      if (n.has(code)) n.delete(code);
      else n.add(code);
      return n;
    });

  return (
    <Modal
      open
      size="lg"
      onClose={onClose}
      title={role ? `Edit ${role.name}` : "Create a role"}
      description="You can only grant permissions that your own role has."
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={() => save.mutate()} loading={save.isPending} disabled={name.trim().length < 2}>
            {role ? "Save changes" : "Create role"}
          </Button>
        </>
      }
    >
      <div className="form-stack">
        {error && <Alert>{error}</Alert>}
        <div className="form-row">
          <Field label="Name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Billing Manager" autoFocus />
          <Field label="Description" value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Optional" />
        </div>
        <div className="row-between">
          <span className="label">Permissions ({selected.size})</span>
          <div className="row">
            <Button variant="ghost" size="sm" onClick={() => setSelected(new Set(me?.permissions ?? []))}>
              Select all I can grant
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setSelected(new Set())}>
              Clear
            </Button>
          </div>
        </div>
        {PERMISSION_GROUPS.map((g) => (
          <div key={g.group}>
            <div className="faint small" style={{ fontWeight: 650, marginBottom: 6 }}>
              {g.group}
            </div>
            <div className="grid grid-2" style={{ gap: 8 }}>
              {g.codes.map((code) => {
                const grantable = !!me?.permissions.includes(code);
                const on = selected.has(code);
                return (
                  <label key={code} className={`checkbox ${on ? "checked" : ""} ${!grantable && !on ? "disabled" : ""}`} title={grantable ? undefined : "Your role doesn't have this permission"}>
                    <input type="checkbox" checked={on} disabled={!grantable && !on} onChange={() => toggle(code)} />
                    <span>
                      <span className="mono small" style={{ fontWeight: 600 }}>
                        {code}
                      </span>
                      <div className="faint small">{describe(code)}</div>
                    </span>
                  </label>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </Modal>
  );
}
