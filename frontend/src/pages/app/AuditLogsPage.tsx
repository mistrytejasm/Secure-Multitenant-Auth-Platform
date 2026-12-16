import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, ScrollText } from "lucide-react";
import { Fragment, useState } from "react";
import { Alert, Badge, Button, Card, EmptyState, SkeletonRows } from "../../components/ui";
import { api, errorMessage } from "../../lib/api";
import { dateTime, timeAgo } from "../../lib/format";
import type { AuditLog } from "../../lib/types";

const PAGE = 25;
const FILTERS = [
  { label: "All events", value: "" },
  { label: "Successful logins", value: "auth.login_succeeded" },
  { label: "Failed logins", value: "auth.login_failed" },
  { label: "Permission denied", value: "authz.denied" },
  { label: "Token reuse detected", value: "auth.refresh_token_reuse_detected" },
  { label: "Role created", value: "role.created" },
  { label: "Role updated", value: "role.updated" },
  { label: "MFA enabled", value: "mfa.enabled" },
  { label: "Password changed", value: "auth.password_changed" },
  { label: "Member invited", value: "membership.invited" },
  { label: "API key created", value: "api_key.created" },
];

function tone(event: string): "danger" | "warning" | "success" | "brand" | undefined {
  if (/fail|denied|reuse|locked/.test(event)) return "danger";
  if (/revok|remov|delet|suspend|disable/.test(event)) return "warning";
  if (/succeeded|created|enabled|verified|accepted|registered/.test(event)) return "success";
  return "brand";
}

export function AuditLogsPage() {
  const [offset, setOffset] = useState(0);
  const [eventType, setEventType] = useState("");
  const [open, setOpen] = useState<string | null>(null);

  const q = useQuery({
    queryKey: ["audit", offset, eventType],
    queryFn: async () =>
      (
        await api.get<{ items: AuditLog[]; total: number }>("/audit-logs", {
          params: { limit: PAGE, offset, ...(eventType ? { event_type: eventType } : {}) },
        })
      ).data,
    placeholderData: keepPreviousData,
  });
  const total = q.data?.total ?? 0;

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Audit log</h1>
          <p>Security-relevant activity in this organization, newest first.</p>
        </div>
        <select
          className="select"
          style={{ width: 230 }}
          value={eventType}
          onChange={(e) => {
            setEventType(e.target.value);
            setOffset(0);
          }}
          aria-label="Filter events"
        >
          {FILTERS.map((f) => (
            <option key={f.value} value={f.value}>
              {f.label}
            </option>
          ))}
        </select>
      </div>

      <Card
        flush
        footer={
          total > 0 && (
            <div className="row-between" style={{ width: "100%" }}>
              <span className="faint small">
                {offset + 1}–{Math.min(offset + PAGE, total)} of {total}
              </span>
              <div className="row">
                <Button variant="secondary" size="sm" icon={ChevronLeft} disabled={offset === 0} onClick={() => setOffset((o) => Math.max(0, o - PAGE))}>
                  Previous
                </Button>
                <Button variant="secondary" size="sm" disabled={offset + PAGE >= total} onClick={() => setOffset((o) => o + PAGE)}>
                  Next <ChevronRight size={14} />
                </Button>
              </div>
            </div>
          )
        }
      >
        {q.isLoading ? (
          <SkeletonRows rows={6} cols={4} />
        ) : q.isError ? (
          <div className="card-body">
            <Alert>{errorMessage(q.error)}</Alert>
          </div>
        ) : q.data!.items.length === 0 ? (
          <EmptyState icon={ScrollText} title="No events found" />
        ) : (
          <div className="table-wrap" style={{ opacity: q.isPlaceholderData ? 0.6 : 1, transition: "opacity .15s" }}>
            <table className="table">
              <thead>
                <tr>
                  <th>Event</th>
                  <th>Actor</th>
                  <th className="hide-sm">IP address</th>
                  <th>When</th>
                </tr>
              </thead>
              <tbody>
                {q.data!.items.map((a) => (
                  <Fragment key={a.id}>
                    <tr style={{ cursor: "pointer" }} onClick={() => setOpen(open === a.id ? null : a.id)}>
                      <td>
                        <Badge tone={tone(a.event_type)}>
                          <span className="mono">{a.event_type}</span>
                        </Badge>
                      </td>
                      <td>{a.user_email ?? <span className="faint">system</span>}</td>
                      <td className="hide-sm mono faint">{a.ip_address ?? "—"}</td>
                      <td title={dateTime(a.created_at)} className="faint">
                        {timeAgo(a.created_at)}
                      </td>
                    </tr>
                    {open === a.id && (
                      <tr>
                        <td colSpan={4} style={{ background: "var(--bg-subtle)" }}>
                          <pre className="mono small" style={{ margin: 0, whiteSpace: "pre-wrap" }}>
                            {JSON.stringify({ at: a.created_at, ...a.details }, null, 2)}
                          </pre>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}
