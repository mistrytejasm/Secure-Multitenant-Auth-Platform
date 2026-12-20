import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Building2, CheckCircle2, Circle, KeyRound, ScrollText, ShieldAlert, ShieldCheck, Users } from "lucide-react";
import { Link } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import { Badge, Card } from "../../components/ui";
import { api } from "../../lib/api";
import { dateTime, PERMISSION_GROUPS, timeAgo } from "../../lib/format";
import { fetchKbs, kbKeys } from "../../lib/rag";
import type { ApiKey, AuditLog, Member, Role } from "../../lib/types";

function Stat({ icon: Icon, label, value, to }: { icon: typeof Users; label: string; value: string | number; to?: string }) {
  const body = (
    <div className="card stat fade-in" style={{ height: "100%" }}>
      <div className="stat-label">
        <Icon size={16} /> {label}
      </div>
      <div className="stat-value">{value}</div>
    </div>
  );
  return to ? (
    <Link to={to} style={{ color: "inherit", textDecoration: "none" }}>
      {body}
    </Link>
  ) : (
    body
  );
}

export function OverviewPage() {
  const { me, can } = useAuth();
  const members = useQuery({ queryKey: ["members"], queryFn: async () => (await api.get<Member[]>("/memberships")).data, enabled: can("memberships:read") });
  const roles = useQuery({ queryKey: ["roles"], queryFn: async () => (await api.get<Role[]>("/roles")).data, enabled: can("roles:read") });
  const keys = useQuery({ queryKey: ["api-keys"], queryFn: async () => (await api.get<ApiKey[]>("/api-keys")).data, enabled: can("api_keys:create") });
  const audit = useQuery({
    queryKey: ["audit", "recent"],
    queryFn: async () => (await api.get<{ items: AuditLog[] }>("/audit-logs", { params: { limit: 6 } })).data.items,
    enabled: can("audit_logs:read"),
  });
  if (!me) return null;

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Welcome, {me.name.split(" ")[0]} 👋</h1>
          <p>
            You're signed in to <b>{me.tenant.name}</b> as <b>{me.role}</b>.
          </p>
        </div>
      </div>

      {!me.mfa_enabled && (
        <div className="alert alert-warning" style={{ marginBottom: 18 }}>
          <ShieldAlert size={16} />
          <div style={{ flex: 1 }}>
            <b>Protect your account with two-factor authentication.</b> It takes a minute and blocks most account takeovers.
          </div>
          <Link to="/app/security" className="btn btn-secondary btn-sm">
            Enable MFA
          </Link>
        </div>
      )}

      {can("knowledge_bases:read") && (
        <div style={{ marginBottom: 18 }}>
          <GetStarted />
        </div>
      )}

      <div className="grid grid-4" style={{ marginBottom: 18 }}>
        <Stat icon={Users} label="Members" value={members.data?.length ?? "—"} to={can("memberships:read") ? "/app/members" : undefined} />
        <Stat icon={ShieldCheck} label="Roles" value={roles.data?.length ?? "—"} to={can("roles:read") ? "/app/roles" : undefined} />
        <Stat icon={KeyRound} label="Active API keys" value={keys.data?.filter((k) => k.is_active).length ?? "—"} to={can("api_keys:create") ? "/app/api-keys" : undefined} />
        <Stat icon={Building2} label="Your organizations" value={me.tenants.length} />
      </div>

      <div className="grid grid-2">
        <Card title="Your access" description="Effective permissions from your role in this organization.">
          <dl className="kv" style={{ marginBottom: 18 }}>
            <dt>Email</dt>
            <dd>{me.email}</dd>
            <dt>Organization</dt>
            <dd>
              {me.tenant.name} <span className="faint mono small">({me.tenant.slug})</span>
            </dd>
            <dt>Role</dt>
            <dd>
              <Badge tone="brand">{me.role}</Badge>
            </dd>
            <dt>Two-factor auth</dt>
            <dd>{me.mfa_enabled ? <Badge tone="success" dot>Enabled</Badge> : <Badge tone="warning" dot>Off</Badge>}</dd>
            <dt>Member since</dt>
            <dd>{dateTime(me.created_at)}</dd>
          </dl>
          <div className="stack-sm">
            {PERMISSION_GROUPS.map((g) => {
              const held = g.codes.filter((c) => me.permissions.includes(c));
              return (
                <div key={g.group} className="row" style={{ alignItems: "flex-start" }}>
                  <span className="faint small" style={{ width: 80, flex: "none", paddingTop: 2 }}>
                    {g.group}
                  </span>
                  <div className="chips">
                    {held.length ? held.map((c) => <Badge key={c}>{c.split(":")[1]}</Badge>) : <span className="faint small">No access</span>}
                  </div>
                </div>
              );
            })}
          </div>
        </Card>

        <Card
          title="Recent activity"
          description="Latest security events in this organization."
          actions={can("audit_logs:read") && <Link to="/app/audit-logs" className="btn btn-ghost btn-sm">View all</Link>}
          flush
        >
          {!can("audit_logs:read") ? (
            <div className="empty">
              <div className="empty-icon">
                <ScrollText size={22} />
              </div>
              <p className="small">Your role can't view the audit log.</p>
            </div>
          ) : (
            <div>
              {(audit.data ?? []).map((a) => (
                <div key={a.id} className="row" style={{ padding: "12px 20px", borderBottom: "1px solid var(--border)" }}>
                  <CheckCircle2 size={16} color="var(--brand)" />
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div className="mono small" style={{ fontWeight: 600 }}>
                      {a.event_type}
                    </div>
                    <div className="faint small">{a.user_email ?? "system"}</div>
                  </div>
                  <span className="faint small">{timeAgo(a.created_at)}</span>
                </div>
              ))}
              {audit.data?.length === 0 && <p className="empty small">No events yet.</p>}
            </div>
          )}
        </Card>
      </div>
    </>
  );
}

/** Three steps from an empty workspace to a first answer; each ticks off from real data. */
function GetStarted() {
  const { can } = useAuth();
  const kbs = useQuery({ queryKey: kbKeys.all, queryFn: fetchKbs });
  if (!kbs.data) return null;
  const hasKb = kbs.data.length > 0;
  const hasDocs = kbs.data.some((k) => k.completed_count > 0);
  const first = kbs.data[0];
  const steps = [
    { done: hasKb, title: "Create a knowledge base", text: "A collection such as \"HR policies\".", to: "/app/knowledge-bases", show: can("knowledge_bases:create") || hasKb },
    { done: hasDocs, title: "Upload documents", text: "PDF, Word, web pages, text or scanned images, in any language.", to: first ? `/app/knowledge-bases/${first.id}` : "/app/knowledge-bases", show: true },
    { done: false, title: "Ask a question", text: "Get an answer with sources you can check.", to: "/app/chat", show: can("chat:use") },
  ].filter((s) => s.show);
  const next = steps.findIndex((s) => !s.done);
  return (
    <Card title={hasDocs ? "Ask your documents" : "Get started"} description={hasDocs ? "Your documents are ready to answer questions." : "From an empty workspace to your first answer in three steps."}>
      <div className="grid grid-3">
        {steps.map((s, i) => (
          <Link key={s.title} to={s.to} className="option-card" style={{ textDecoration: "none" }} aria-pressed={i === next}>
            <b>
              {s.done ? <CheckCircle2 size={15} color="var(--success)" /> : <Circle size={15} className="faint" />} {i + 1}. {s.title}
              {i === next && <ArrowRight size={14} style={{ marginLeft: "auto" }} />}
            </b>
            <span>{s.text}</span>
          </Link>
        ))}
      </div>
    </Card>
  );
}
