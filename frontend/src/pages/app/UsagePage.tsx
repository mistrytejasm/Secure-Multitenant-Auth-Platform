import { useQuery } from "@tanstack/react-query";
import { Activity, Coins, Cpu, FileText, HardDrive } from "lucide-react";
import { useState } from "react";
import { Alert, Card, EmptyState, SkeletonRows } from "../../components/ui";
import { api, errorMessage } from "../../lib/api";
import { formatBytes, formatNumber } from "../../lib/rag";

type Summary = {
  totals: { input_tokens: number; output_tokens: number; total_tokens: number; cost_usd: number; calls: number };
  by_operation: Record<string, { input_tokens: number; output_tokens: number; calls: number; models: string[] }>;
  days: number;
  daily: { day: string; input_tokens: number; output_tokens: number }[];
  top_documents: { document_id: string; filename: string; tokens: number }[];
  quotas: Record<string, { used: number; limit: number; period: string }>;
};

const OPERATION_NAMES: Record<string, string> = {
  embed_document: "Embedding documents",
  ocr_vision: "OCR (reading scans and images)",
  embed_query: "Embedding questions",
  rerank: "Ranking passages",
  llm_answer: "Writing answers",
  llm_rewrite: "Rewriting follow-up questions",
  search_embed_query: "Search: embedding",
  search_rerank: "Search: ranking",
};

const QUOTA_NAMES: Record<string, { label: string; fmt: (n: number) => string }> = {
  storage_bytes: { label: "Storage", fmt: formatBytes },
  tokens: { label: "Tokens this month", fmt: formatNumber },
};

export function UsagePage() {
  const [days, setDays] = useState(30);
  const q = useQuery({
    queryKey: ["usage", days],
    queryFn: async () => (await api.get<Summary>("/usage/summary", { params: { days } })).data,
  });

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Usage</h1>
          <p>Tokens used by document processing and questions in this organization, and how close you are to your limits.</p>
        </div>
        <select className="select" style={{ width: 160 }} value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label="Time range">
          {[7, 30, 90, 365].map((d) => (
            <option key={d} value={d}>
              Last {d} days
            </option>
          ))}
        </select>
      </div>

      {q.isLoading ? (
        <Card>
          <SkeletonRows rows={4} />
        </Card>
      ) : q.isError ? (
        <Alert>{errorMessage(q.error)}</Alert>
      ) : (
        <div style={{ display: "grid", gap: 18 }}>
          <div className="grid grid-4">
            <StatTile icon={Coins} label="Total tokens" value={formatNumber(q.data!.totals.total_tokens)} />
            <StatTile icon={Activity} label="Input / output" value={`${short(q.data!.totals.input_tokens)} / ${short(q.data!.totals.output_tokens)}`} />
            <StatTile icon={Cpu} label="Model calls" value={formatNumber(q.data!.totals.calls)} />
            <StatTile icon={HardDrive} label="Storage used" value={formatBytes(q.data!.quotas.storage_bytes?.used ?? 0)} />
          </div>

          <Card title="Limits">
            <div style={{ display: "grid", gap: 16 }}>
              {Object.entries(q.data!.quotas).map(([metric, v]) => {
                const meta = QUOTA_NAMES[metric] ?? { label: metric, fmt: formatNumber };
                const pct = v.limit > 0 ? Math.min(100, (100 * v.used) / v.limit) : 0;
                return (
                  <div key={metric}>
                    <div className="row-between small" style={{ marginBottom: 6 }}>
                      <b>{meta.label}</b>
                      <span className="muted">
                        {meta.fmt(v.used)} of {v.limit > 0 ? meta.fmt(v.limit) : "unlimited"}
                        {v.limit > 0 && ` · ${pct.toFixed(pct < 1 ? 2 : 0)}%`}
                      </span>
                    </div>
                    <div className={`meter ${pct >= 100 ? "full" : pct >= 80 ? "warn" : ""}`} role="meter" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100} aria-label={meta.label}>
                      <span style={{ width: `${Math.max(pct, v.used > 0 ? 0.5 : 0)}%` }} />
                    </div>
                  </div>
                );
              })}
            </div>
          </Card>

          <div className="grid grid-2" style={{ alignItems: "start" }}>
            <Card flush title="Where tokens go">
              {Object.keys(q.data!.by_operation).length === 0 ? (
                <EmptyState icon={Activity} title="No usage yet">
                  Upload a document or ask a question to see usage here.
                </EmptyState>
              ) : (
                <OperationTable data={q.data!} />
              )}
            </Card>
            <Card flush title="Documents that cost the most to process">
              {q.data!.top_documents.length === 0 ? (
                <EmptyState icon={FileText} title="No documents processed yet" />
              ) : (
                <div className="table-wrap">
                  <table className="table">
                    <tbody>
                      {q.data!.top_documents.map((d) => (
                        <tr key={d.document_id}>
                          <td className="ellipsis" style={{ maxWidth: 260, fontWeight: 600 }}>
                            {d.filename}
                          </td>
                          <td style={{ textAlign: "right" }} className="muted">
                            {formatNumber(d.tokens)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </div>
        </div>
      )}
    </>
  );
}

function OperationTable({ data }: { data: Summary }) {
  const rows = Object.entries(data.by_operation)
    .map(([op, v]) => ({ op, ...v, total: v.input_tokens + v.output_tokens }))
    .sort((a, b) => b.total - a.total);
  const max = Math.max(1, ...rows.map((r) => r.total));
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>Step</th>
            <th>Tokens</th>
            <th className="hide-sm" style={{ textAlign: "right" }}>
              Calls
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.op}>
              <td>
                <div style={{ fontWeight: 600 }}>{OPERATION_NAMES[r.op] ?? r.op}</div>
                <div className="faint small mono ellipsis" style={{ maxWidth: 240 }}>
                  {[...new Set(r.models)].join(", ")}
                </div>
              </td>
              <td style={{ minWidth: 160 }}>
                <div className="bar-cell">
                  <div className="meter">
                    <span style={{ width: `${(100 * r.total) / max}%` }} />
                  </div>
                  <span className="small muted" style={{ minWidth: 56, textAlign: "right" }}>
                    {short(r.total)}
                  </span>
                </div>
              </td>
              <td className="hide-sm muted" style={{ textAlign: "right" }}>
                {formatNumber(r.calls)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function StatTile({ icon: Icon, label, value }: { icon: typeof Coins; label: string; value: string }) {
  return (
    <div className="card stat fade-in">
      <div className="stat-label">
        <Icon size={16} /> {label}
      </div>
      <div className="stat-value">{value}</div>
    </div>
  );
}

function short(n: number) {
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)}M`;
  if (n >= 1e4) return `${Math.round(n / 1e3)}k`;
  return formatNumber(n);
}
