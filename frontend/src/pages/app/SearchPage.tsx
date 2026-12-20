import { useMutation, useQuery } from "@tanstack/react-query";
import { FileText, Search, SearchX } from "lucide-react";
import { useState } from "react";
import { Alert, Badge, Button, Card, EmptyState } from "../../components/ui";
import { api, errorMessage } from "../../lib/api";
import { fetchKbs, formatMs, kbKeys, pagesLabel, type Source } from "../../lib/rag";

type Result = { results: Source[]; timings_ms: Record<string, number>; counts: Record<string, number> };

const MODES = [
  { id: "hybrid", label: "Hybrid", hint: "meaning + keywords (default)" },
  { id: "dense", label: "Meaning", hint: "finds paraphrases and other languages" },
  { id: "sparse", label: "Keywords", hint: "exact words, codes and names" },
] as const;

/** Retrieval without the AI answer: see exactly which passages a question finds and why. */
export function SearchPage() {
  const kbs = useQuery({ queryKey: kbKeys.all, queryFn: fetchKbs });
  const [query, setQuery] = useState("");
  const [kb, setKb] = useState("");
  const [mode, setMode] = useState<(typeof MODES)[number]["id"]>("hybrid");
  const [rerank, setRerank] = useState(true);

  const run = useMutation({
    mutationFn: async () =>
      (
        await api.post<Result>(
          "/search",
          { query: query.trim(), mode, rerank, top_k: 8, knowledge_base_ids: kb ? [kb] : null },
          { timeout: 120000 },
        )
      ).data,
  });

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Search</h1>
          <p>See which passages a question finds, and how each search method scores them. No AI answer is written.</p>
        </div>
      </div>
      <Card>
        <form
          className="form-stack"
          onSubmit={(e) => {
            e.preventDefault();
            if (query.trim()) run.mutate();
          }}
        >
          <div className="row" style={{ gap: 10, flexWrap: "wrap" }}>
            <input className="input" style={{ flex: "1 1 320px" }} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="e.g. How many days of bereavement leave?" aria-label="Search query" autoFocus maxLength={4000} />
            <select className="select" style={{ flex: "0 1 220px" }} value={kb} onChange={(e) => setKb(e.target.value)} aria-label="Knowledge base">
              <option value="">All knowledge bases</option>
              {(kbs.data ?? []).map((k) => (
                <option key={k.id} value={k.id}>
                  {k.name}
                </option>
              ))}
            </select>
            <Button type="submit" icon={Search} loading={run.isPending} disabled={!query.trim()}>
              Search
            </Button>
          </div>
          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
            {MODES.map((m) => (
              <button key={m.id} type="button" className={`btn btn-sm ${mode === m.id ? "btn-secondary" : "btn-ghost"}`} aria-pressed={mode === m.id} onClick={() => setMode(m.id)} title={m.hint}>
                {m.label}
              </button>
            ))}
            <label className={`checkbox ${rerank ? "checked" : ""}`} style={{ marginLeft: "auto" }}>
              <input type="checkbox" checked={rerank} onChange={(e) => setRerank(e.target.checked)} />
              Re-rank with the AI ranker <span className="faint small">(more accurate, slower)</span>
            </label>
          </div>
        </form>
      </Card>

      <div style={{ marginTop: 18, display: "grid", gap: 10 }}>
        {run.isPending && (
          <div className="card" style={{ padding: 18 }}>
            <div className="progress indeterminate">
              <span />
            </div>
            <p className="faint small" style={{ marginTop: 8 }}>
              {rerank ? "Searching, then ranking the best candidates…" : "Searching…"}
            </p>
          </div>
        )}
        {run.isError && <Alert>{errorMessage(run.error)}</Alert>}
        {run.data &&
          (run.data.results.length === 0 ? (
            <div className="card">
              <EmptyState icon={SearchX} title="No matching passages">
                Try other words, or the Meaning mode to match across languages.
              </EmptyState>
            </div>
          ) : (
            <>
              <div className="faint small">
                {run.data.results.length} {run.data.results.length === 1 ? "passage" : "passages"} · {Object.entries(run.data.timings_ms).map(([k, v]) => `${k} ${formatMs(v)}`).join(" · ")}
              </div>
              {run.data.results.map((r) => (
                <div key={r.chunk_id} className="chunk fade-in">
                  <div className="chunk-head">
                    <span className="source-num">{r.marker}</span>
                    <FileText size={14} />
                    <b style={{ color: "var(--text)" }}>{r.document_name}</b>
                    {pagesLabel(r.page_start, r.page_end) && <span>{pagesLabel(r.page_start, r.page_end)}</span>}
                    {r.section && <span className="ellipsis" style={{ maxWidth: 360 }}>{r.section}</span>}
                  </div>
                  <p className="source-text">{r.snippet}{r.snippet.length >= 400 ? "…" : ""}</p>
                  <div className="score-row" style={{ marginTop: 8 }}>
                    {r.scores.rerank != null && <Badge tone="brand">ranker {r.scores.rerank.toFixed(3)}</Badge>}
                    {r.scores.dense != null && <Badge>meaning {r.scores.dense.toFixed(3)}</Badge>}
                    {r.scores.sparse != null && <Badge>keywords {r.scores.sparse.toFixed(2)}</Badge>}
                    <Badge>fused {r.scores.rrf.toFixed(4)}</Badge>
                  </div>
                </div>
              ))}
            </>
          ))}
      </div>
    </>
  );
}
