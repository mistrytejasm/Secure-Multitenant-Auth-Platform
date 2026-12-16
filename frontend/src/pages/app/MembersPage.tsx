import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MailPlus, MoreHorizontal, Search, ShieldOff, UserCheck, UserMinus, Users } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";
import { Can, useAuth } from "../../auth/AuthContext";
import {
  Alert,
  Avatar,
  Badge,
  Button,
  Card,
  ConfirmDialog,
  Dropdown,
  EmptyState,
  Field,
  Modal,
  SkeletonRows,
  useToast,
} from "../../components/ui";
import { api, errorMessage } from "../../lib/api";
import { timeAgo } from "../../lib/format";
import type { Invitation, Member, Role } from "../../lib/types";

export function MembersPage() {
  const { me, can } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const [query, setQuery] = useState("");
  const [inviteOpen, setInviteOpen] = useState(false);
  const [confirm, setConfirm] = useState<{ kind: "remove" | "suspend"; member: Member } | null>(null);

  const members = useQuery({ queryKey: ["members"], queryFn: async () => (await api.get<Member[]>("/memberships")).data });
  const roles = useQuery({ queryKey: ["roles"], queryFn: async () => (await api.get<Role[]>("/roles")).data, enabled: can("roles:read") });
  const invitations = useQuery({
    queryKey: ["invitations"],
    queryFn: async () => (await api.get<Invitation[]>("/invitations")).data,
    enabled: can("memberships:invite"),
  });

  const filtered = useMemo(() => {
    const q = query.toLowerCase();
    return (members.data ?? []).filter((m) => !q || m.name.toLowerCase().includes(q) || m.email.toLowerCase().includes(q));
  }, [members.data, query]);

  const update = useMutation({
    mutationFn: ({ id, body }: { id: string; body: { role_id?: string; status?: string } }) => api.patch(`/memberships/${id}`, body),
    onSuccess: (_, v) => {
      qc.invalidateQueries({ queryKey: ["members"] });
      qc.invalidateQueries({ queryKey: ["roles"] });
      toast({ kind: "success", title: v.body.status ? `Member ${v.body.status === "active" ? "reactivated" : "suspended"}` : "Role updated" });
    },
    onError: (e) => toast({ kind: "error", title: "Update failed", description: errorMessage(e) }),
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/memberships/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["members"] });
      toast({ kind: "success", title: "Member removed" });
    },
    onError: (e) => toast({ kind: "error", title: "Couldn't remove member", description: errorMessage(e) }),
  });
  const revokeInvite = useMutation({
    mutationFn: (id: string) => api.delete(`/invitations/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["invitations"] });
      toast({ kind: "success", title: "Invitation revoked" });
    },
    onError: (e) => toast({ kind: "error", title: "Couldn't revoke", description: errorMessage(e) }),
  });

  const canUpdate = can("memberships:update");
  const canRemove = can("memberships:remove");

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Members</h1>
          <p>People with access to {me?.tenant.name}.</p>
        </div>
        <Can permission="memberships:invite">
          <Button icon={MailPlus} onClick={() => setInviteOpen(true)}>
            Invite member
          </Button>
        </Can>
      </div>

      <div className="stack">
        <Card
          flush
          title={`${members.data?.length ?? 0} member${members.data?.length === 1 ? "" : "s"}`}
          actions={
            <div className="input-wrap" style={{ width: 240 }}>
              <input className="input" placeholder="Search name or email" value={query} onChange={(e) => setQuery(e.target.value)} style={{ height: 34 }} />
              <span className="input-action" style={{ top: 1, pointerEvents: "none" }}>
                <Search size={15} />
              </span>
            </div>
          }
        >
          {members.isLoading ? (
            <SkeletonRows cols={4} />
          ) : members.isError ? (
            <div className="card-body">
              <Alert>{errorMessage(members.error)}</Alert>
            </div>
          ) : filtered.length === 0 ? (
            <EmptyState icon={Users} title="No members match your search" />
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Member</th>
                    <th>Role</th>
                    <th>Status</th>
                    <th className="hide-sm">Joined</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((m) => {
                    const isMe = m.id === me?.membership_id;
                    return (
                      <tr key={m.id}>
                        <td>
                          <div className="person">
                            <Avatar name={m.name} />
                            <div style={{ minWidth: 0 }}>
                              <div className="name">
                                {m.name} {isMe && <Badge>You</Badge>}
                              </div>
                              <div className="sub">{m.email}</div>
                            </div>
                          </div>
                        </td>
                        <td>
                          {canUpdate && !isMe && roles.data ? (
                            <select
                              className="select"
                              style={{ height: 32, width: 160 }}
                              value={m.role_id}
                              disabled={update.isPending}
                              onChange={(e) => update.mutate({ id: m.id, body: { role_id: e.target.value } })}
                              aria-label={`Role for ${m.name}`}
                            >
                              {roles.data.map((r) => (
                                <option key={r.id} value={r.id}>
                                  {r.name}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <Badge tone="brand">{m.role_name}</Badge>
                          )}
                        </td>
                        <td>
                          {m.status === "active" ? (
                            <Badge tone="success" dot>
                              Active
                            </Badge>
                          ) : (
                            <Badge tone="warning" dot>
                              Suspended
                            </Badge>
                          )}
                        </td>
                        <td className="hide-sm faint">{timeAgo(m.joined_at)}</td>
                        <td>
                          {!isMe && (canUpdate || canRemove) && (
                            <div className="cell-actions">
                              <Dropdown
                                trigger={() => (
                                  <button className="btn btn-ghost btn-sm btn-icon" aria-label={`Actions for ${m.name}`}>
                                    <MoreHorizontal size={16} />
                                  </button>
                                )}
                              >
                                {(close) => (
                                  <>
                                    {canUpdate &&
                                      (m.status === "active" ? (
                                        <button
                                          className="menu-item"
                                          onClick={() => {
                                            close();
                                            setConfirm({ kind: "suspend", member: m });
                                          }}
                                        >
                                          <ShieldOff size={15} /> Suspend access
                                        </button>
                                      ) : (
                                        <button
                                          className="menu-item"
                                          onClick={() => {
                                            close();
                                            update.mutate({ id: m.id, body: { status: "active" } });
                                          }}
                                        >
                                          <UserCheck size={15} /> Reactivate
                                        </button>
                                      ))}
                                    {canRemove && (
                                      <button
                                        className="menu-item danger"
                                        onClick={() => {
                                          close();
                                          setConfirm({ kind: "remove", member: m });
                                        }}
                                      >
                                        <UserMinus size={15} /> Remove from organization
                                      </button>
                                    )}
                                  </>
                                )}
                              </Dropdown>
                            </div>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        <Can permission="memberships:invite">
          <Card flush title="Pending invitations" description="Invitations expire after 7 days and can be accepted only by the invited address.">
            {invitations.isLoading ? (
              <SkeletonRows rows={2} cols={3} />
            ) : (invitations.data ?? []).length === 0 ? (
              <EmptyState icon={MailPlus} title="No pending invitations" />
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Email</th>
                      <th>Role</th>
                      <th>Expires</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {invitations.data!.map((i) => (
                      <tr key={i.id}>
                        <td style={{ fontWeight: 600 }}>{i.email}</td>
                        <td>
                          <Badge tone="brand">{i.role_name}</Badge>
                        </td>
                        <td>{i.expired ? <Badge tone="danger">Expired</Badge> : <span className="faint">{timeAgo(i.expires_at)}</span>}</td>
                        <td>
                          <div className="cell-actions">
                            <Button variant="danger-ghost" size="sm" onClick={() => revokeInvite.mutate(i.id)} loading={revokeInvite.isPending && revokeInvite.variables === i.id}>
                              Revoke
                            </Button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </Can>
      </div>

      <InviteModal open={inviteOpen} onClose={() => setInviteOpen(false)} roles={roles.data ?? []} />
      <ConfirmDialog
        open={!!confirm}
        title={confirm?.kind === "remove" ? "Remove member?" : "Suspend member?"}
        message={
          confirm?.kind === "remove"
            ? `${confirm.member.name} will immediately lose access to ${me?.tenant.name}. You can invite them again later.`
            : `${confirm?.member.name} will be signed out of ${me?.tenant.name} on their next request until reactivated.`
        }
        confirmLabel={confirm?.kind === "remove" ? "Remove" : "Suspend"}
        loading={remove.isPending || update.isPending}
        onClose={() => setConfirm(null)}
        onConfirm={async () => {
          if (!confirm) return;
          if (confirm.kind === "remove") await remove.mutateAsync(confirm.member.id).catch(() => {});
          else await update.mutateAsync({ id: confirm.member.id, body: { status: "suspended" } }).catch(() => {});
          setConfirm(null);
        }}
      />
    </>
  );
}

function InviteModal({ open, onClose, roles }: { open: boolean; onClose: () => void; roles: Role[] }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [email, setEmail] = useState("");
  const [roleId, setRoleId] = useState("");
  const [error, setError] = useState("");
  const effectiveRole = roleId || roles.find((r) => r.name === "Member")?.id || roles[0]?.id || "";

  const invite = useMutation({
    mutationFn: () => api.post("/invitations", { email, role_id: effectiveRole }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["invitations"] });
      toast({ kind: "success", title: "Invitation sent", description: `${email} will receive an email with a join link.` });
      setEmail("");
      setRoleId("");
      onClose();
    },
    onError: (e) => setError(errorMessage(e)),
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setError("");
    invite.mutate();
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Invite a member"
      description="They'll get an email link. They can sign in or create an account with that address."
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={submit} loading={invite.isPending} disabled={!/\S+@\S+\.\S+/.test(email) || !effectiveRole}>
            Send invitation
          </Button>
        </>
      }
    >
      <form className="form-stack" onSubmit={submit}>
        {error && <Alert>{error}</Alert>}
        <Field label="Email address" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="teammate@company.com" autoFocus />
        <div className="field">
          <label htmlFor="invite-role">Role</label>
          <select id="invite-role" className="select" value={effectiveRole} onChange={(e) => setRoleId(e.target.value)}>
            {roles.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name} · {r.permissions.length} permissions
              </option>
            ))}
          </select>
          <span className="hint">You can only assign roles whose permissions you also hold.</span>
        </div>
      </form>
    </Modal>
  );
}
