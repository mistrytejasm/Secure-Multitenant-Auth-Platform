import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  BookOpen,
  Check,
  Download,
  FileText,
  Lock,
  MessageSquare,
  RefreshCw,
  RotateCcw,
  Search,
  Trash2,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import { DocStatusBadge, FileIcon, StepsLine, Tabs } from "../../components/rag";
import { Uploader } from "../../components/rag/Uploader";
import { Alert, Avatar, Badge, Button, Card, ConfirmDialog, EmptyState, Modal, SkeletonRows, useToast } from "../../components/ui";
import { api, errorMessage } from "../../lib/api";
import { colorFor, dateTime, timeAgo } from "../../lib/format";
import {
  formatBytes,
  formatMs,
  formatNumber,
  isProcessing,
  kbKeys,
  languageName,
  type ChunkRow,
  type IngestionJob,
  type KbMember,
  type KnowledgeBase,
  type RagDocument,
} from "../../lib/rag";
import type { Member } from "../../lib/types";

type Tab = "documents" | "access" | "settings";
type Filter = "all" | "ready" | "processing" | "failed";

export function KnowledgeBasePage() {
  const { kbId = "" } = useParams();
  const { can } = useAuth();
  const [tab, setTab] = useState<Tab>("documents");
  const kb = useQuery({
    queryKey: kbKeys.one(kbId),
    queryFn: async () => (await api.get<KnowledgeBase>(`/knowledge-bases/${kbId}`)).data,
  });

  if (kb.isLoading)
    return (
      <Card>
        <SkeletonRows rows={5} />
      </Card>
    );
  if (kb.isError || !kb.data)
    return (
      <div className="card">
        <EmptyState icon={BookOpen} title="Knowledge base not found" action={<Link to="/app/knowledge-bases" className="btn btn-secondary">Back to knowledge bases</Link>}>
          It may have been deleted, or you don't have access to it.
        </EmptyState>
      </div>
    );
  const k = kb.data;
  const manage = can("knowledge_bases:manage");

  return (
    <>
      <Link to="/app/knowledge-bases" className="faint small" style={{ display: "inline-flex", alignItems: "center", gap: 6, marginBottom: 10 }}>
        <ArrowLeft size={14} /> Knowledge bases
      </Link>
      <div className="page-header">
        <div className="row" style={{ gap: 14, alignItems: "center" }}>
          <span className="kb-icon" style={{ background: colorFor(k.name), width: 46, height: 46 }}>
            <BookOpen size={22} />
          </span>
          <div>
            <h1 style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
              {k.name}
              {k.visibility === "restricted" ? (
                <Badge>
                  <Lock size={11} /> Restricted
                </Badge>
              ) : (
                <Badge>
                  <Users size={11} /> Everyone
                </Badge>
              )}
            </h1>
            <p>{k.description || `${k.completed_count} ready of ${k.document_count} documents · ${formatBytes(k.total_bytes)}`}</p>
          </div>
        </div>
        {can("chat:use") &&
          (k.completed_count ? (
            <Link to={`/app/chat?kb=${k.id}`} className="btn btn-primary">
              <MessageSquare size={16} /> Ask questions
            </Link>
          ) : (
            <Button icon={MessageSquare} disabled title="Available once a document is ready">
              Ask questions
            </Button>
          ))}
      </div>

      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "documents", label: "Documents", count: k.document_count },
          { id: "access", label: "Access", hidden: !manage },
          { id: "settings", label: "Settings" },
        ]}
      />
      {tab === "documents" && <DocumentsTab kb={k} />}
      {tab === "access" && manage && <AccessTab kb={k} />}
      {tab === "settings" && <SettingsTab kb={k} />}
    </>
  );
}

/* ================================================================ documents */
function DocumentsTab({ kb }: { kb: KnowledgeBase }) {
  const { can } = useAuth();
  const [filter, setFilter] = useState<Filter>("all");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<RagDocument | null>(null);
  const qc = useQueryClient();

  const docs = useQuery({
    queryKey: kbKeys.docs(kb.id),
    queryFn: async () => (await api.get<{ items: RagDocument[]; total: number }>(`/knowledge-bases/${kb.id}/documents`, { params: { limit: 200 } })).data,
    // poll while anything is moving through the pipeline; stop when all are settled
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      return items.some((d) => isProcessing(d.status) || d.status === "DELETING") ? 2500 : false;
    },
  });
  const items = useMemo(() => docs.data?.items ?? [], [docs.data]);
  const counts = useMemo(
    () => ({
      all: items.length,
      ready: items.filter((d) => d.status === "COMPLETED").length,
      processing: items.filter((d) => isProcessing(d.status) || d.status === "PENDING_UPLOAD").length,
      failed: items.filter((d) => d.status === "FAILED").length,
    }),
    [items],
  );
  // refresh the KB header counts whenever a document finishes (or starts) processing
  useEffect(() => {
    qc.invalidateQueries({ queryKey: kbKeys.one(kb.id) });
  }, [counts.processing, counts.ready, kb.id, qc]);

  const shown = items.filter(
    (d) =>
      (filter === "all" ||
        (filter === "ready" && d.status === "COMPLETED") ||
        (filter === "failed" && d.status === "FAILED") ||
        (filter === "processing" && (isProcessing(d.status) || d.status === "PENDING_UPLOAD"))) &&
      (!q || d.filename.toLowerCase().includes(q.toLowerCase())),
  );

  return (
    <div style={{ display: "grid", gap: 16 }}>
      {can("documents:upload") && <Uploader kbId={kb.id} />}

      <Card
        flush
        title="Documents"
        actions={
          items.length > 0 && (
            <div className="input-wrap" style={{ width: 220 }}>
              <input className="input" placeholder="Filter by name" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Filter documents by name" style={{ paddingLeft: 32 }} />
              <Search size={14} className="faint" style={{ position: "absolute", left: 11, top: "50%", transform: "translateY(-50%)" }} />
            </div>
          )
        }
      >
        {items.length > 0 && (
          <div className="row" style={{ gap: 6, padding: "0 20px 12px", flexWrap: "wrap" }}>
            {(["all", "ready", "processing", "failed"] as Filter[]).map((f) => (
              <button key={f} className={`btn btn-sm ${filter === f ? "btn-secondary" : "btn-ghost"}`} onClick={() => setFilter(f)} aria-pressed={filter === f}>
                {{ all: "All", ready: "Ready", processing: "Processing", failed: "Failed" }[f]}
                <span className="faint">{counts[f]}</span>
              </button>
            ))}
          </div>
        )}
        {docs.isLoading ? (
          <SkeletonRows cols={4} />
        ) : docs.isError ? (
          <div className="card-body">
            <Alert>{errorMessage(docs.error)}</Alert>
          </div>
        ) : items.length === 0 ? (
          <EmptyState icon={FileText} title="No documents yet">
            {can("documents:upload") ? "Drop files above. They're processed in the background, so you can upload many at once." : "Nobody has uploaded anything here yet."}
          </EmptyState>
        ) : shown.length === 0 ? (
          <EmptyState icon={Search} title="Nothing matches">
            Try a different filter.
          </EmptyState>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Status</th>
                  <th className="hide-sm">Language</th>
                  <th className="hide-sm">Pages</th>
                  <th className="hide-sm">Size</th>
                  <th className="hide-sm">Added</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((d) => (
                  <tr key={d.id} onClick={() => setOpen(d)} style={{ cursor: "pointer" }}>
                    <td style={{ maxWidth: 360 }}>
                      <div className="row" style={{ gap: 10, flexWrap: "nowrap" }}>
                        <FileIcon name={d.filename} />
                        <div style={{ minWidth: 0 }}>
                          <button className="ellipsis" style={{ fontWeight: 600, background: "none", border: 0, padding: 0, font: "inherit", color: "inherit", cursor: "pointer", maxWidth: "100%", display: "block", textAlign: "left" }}>
                            {d.filename}
                          </button>
                          {d.status === "FAILED" && d.error_message && (
                            <div className="small ellipsis" style={{ color: "var(--danger)" }}>
                              {d.error_message}
                            </div>
                          )}
                        </div>
                      </div>
                    </td>
                    <td style={{ minWidth: 150 }}>
                      <DocStatusBadge status={d.status} />
                      {isProcessing(d.status) && <StepsLine status={d.status} />}
                    </td>
                    <td className="hide-sm faint">{languageName(d.language)}</td>
                    <td className="hide-sm faint">
                      {d.page_count ?? "—"}
                      {d.ocr_pages ? <span title="Pages read with OCR"> · OCR {d.ocr_pages}</span> : null}
                    </td>
                    <td className="hide-sm faint">{formatBytes(d.size_bytes ?? d.declared_size_bytes)}</td>
                    <td className="hide-sm faint">{timeAgo(d.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {open && <DocumentModal doc={items.find((d) => d.id === open.id) ?? open} kbId={kb.id} onClose={() => setOpen(null)} />}
    </div>
  );
}

/* ---------------------------------------------------------- document view */
const STAGE_NAMES: Record<string, string> = {
  validate: "Check file",
  extract: "Read text",
  extract_ocr: "OCR",
  ocr: "OCR",
  chunk: "Split into chunks",
  embed: "Create embeddings",
  index: "Index for search",
};

function DocumentModal({ doc, kbId, onClose }: { doc: RagDocument; kbId: string; onClose: () => void }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const [view, setView] = useState<"details" | "chunks">("details");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const live = isProcessing(doc.status);

  const jobs = useQuery({
    queryKey: ["doc-jobs", doc.id, doc.status],
    queryFn: async () => (await api.get<IngestionJob[]>(`/documents/${doc.id}/jobs`)).data,
  });
  const usage = useQuery({
    queryKey: ["doc-usage", doc.id, doc.status],
    queryFn: async () => (await api.get<{ totals: { total_tokens: number }; by_operation: Record<string, { input_tokens: number; calls: number }> }>(`/usage/documents/${doc.id}`)).data,
    enabled: doc.status === "COMPLETED",
  });
  const chunks = useQuery({
    queryKey: ["doc-chunks", doc.id, doc.current_version],
    queryFn: async () => (await api.get<{ items: ChunkRow[] }>(`/documents/${doc.id}/chunks`, { params: { limit: 200 } })).data.items,
    enabled: view === "chunks" && doc.status === "COMPLETED",
  });

  const refresh = () => {
    qc.invalidateQueries({ queryKey: kbKeys.docs(kbId) });
    qc.invalidateQueries({ queryKey: kbKeys.one(kbId) });
    qc.invalidateQueries({ queryKey: kbKeys.all });
  };
  const action = useMutation({
    mutationFn: async (kind: "retry" | "reprocess" | "delete") => {
      if (kind === "delete") return api.delete(`/documents/${doc.id}`);
      if (kind === "retry") return api.post(`/documents/${doc.id}/retry`);
      return api.post(`/documents/${doc.id}/reprocess`, { reason: "manual" });
    },
    onSuccess: (_r, kind) => {
      refresh();
      toast({ kind: "success", title: { retry: "Retry started", reprocess: "Reprocessing started", delete: "Document deleted" }[kind] });
      if (kind === "delete") onClose();
    },
    onError: (e) => toast({ kind: "error", title: "That didn't work", description: errorMessage(e) }),
  });
  const download = async () => {
    try {
      const { data } = await api.get<{ url: string }>(`/documents/${doc.id}/download`);
      window.open(data.url, "_blank", "noopener");
    } catch (e) {
      toast({ kind: "error", title: "Couldn't download", description: errorMessage(e) });
    }
  };

  const current = (jobs.data ?? []).filter((j) => j.version === doc.current_version);
  const totalMs = current.reduce((s, j) => s + (j.duration_ms ?? 0), 0);

  return (
    <>
      <Modal
        open={!confirmDelete}
        onClose={onClose}
        size="lg"
        title={
          <span className="row" style={{ gap: 10, flexWrap: "nowrap" }}>
            <FileIcon name={doc.filename} /> <span className="ellipsis">{doc.filename}</span>
          </span>
        }
        description={
          <span className="row" style={{ gap: 8 }}>
            <DocStatusBadge status={doc.status} /> <span>added {timeAgo(doc.created_at)}</span>
          </span>
        }
        footer={
          <>
            {can("documents:delete") && (
              <Button variant="danger-ghost" icon={Trash2} onClick={() => setConfirmDelete(true)} style={{ marginRight: "auto" }}>
                Delete
              </Button>
            )}
            <Button variant="secondary" icon={Download} onClick={download} disabled={doc.status === "PENDING_UPLOAD"}>
              Download
            </Button>
            {can("documents:upload") && doc.status === "FAILED" && (
              <Button icon={RotateCcw} loading={action.isPending} onClick={() => action.mutate("retry")}>
                Retry
              </Button>
            )}
            {can("documents:upload") && doc.status === "COMPLETED" && (
              <Button variant="secondary" icon={RefreshCw} loading={action.isPending} onClick={() => action.mutate("reprocess")}>
                Reprocess
              </Button>
            )}
          </>
        }
      >
        {doc.status === "FAILED" && (
          <div style={{ marginBottom: 14 }}>
            <Alert>
              <b>Processing failed{doc.error_code ? ` (${doc.error_code})` : ""}.</b> {doc.error_message ?? "See the step that failed below."}
            </Alert>
          </div>
        )}
        <Tabs
          value={view}
          onChange={setView}
          tabs={[
            { id: "details", label: "Details" },
            { id: "chunks", label: "Chunks", count: doc.chunk_count ?? undefined, hidden: doc.status !== "COMPLETED" },
          ]}
        />
        {view === "details" ? (
          <div className="grid grid-2" style={{ alignItems: "start" }}>
            <dl className="kv" style={{ margin: 0 }}>
              <dt className="faint">Language</dt>
              <dd style={{ margin: 0 }}>
                {languageName(doc.language)}
                {doc.languages && Object.keys(doc.languages).length > 1 && (
                  <span className="faint small"> · also {Object.keys(doc.languages).filter((l) => l !== doc.language).map(languageName).join(", ")}</span>
                )}
              </dd>
              <dt className="faint">Pages</dt>
              <dd style={{ margin: 0 }}>
                {doc.page_count ?? "—"}
                {doc.ocr_pages ? ` (${doc.ocr_pages} read with OCR)` : ""}
              </dd>
              <dt className="faint">Size</dt>
              <dd style={{ margin: 0 }}>{formatBytes(doc.size_bytes ?? doc.declared_size_bytes)}</dd>
              <dt className="faint">Chunks</dt>
              <dd style={{ margin: 0 }}>{doc.chunk_count ?? "—"}</dd>
              <dt className="faint" title="Share of the extracted text that ended up in chunks">
                Text kept
              </dt>
              <dd style={{ margin: 0 }}>{doc.coverage_ratio != null ? `${(doc.coverage_ratio * 100).toFixed(1)}%` : "—"}</dd>
              <dt className="faint">Tokens used</dt>
              <dd style={{ margin: 0 }}>{usage.data ? formatNumber(usage.data.totals.total_tokens) : "—"}</dd>
              <dt className="faint">Version</dt>
              <dd style={{ margin: 0 }}>
                {doc.current_version}
                {doc.attempts > 1 ? ` · ${doc.attempts} attempts` : ""}
              </dd>
              <dt className="faint">Finished</dt>
              <dd style={{ margin: 0 }}>{doc.completed_at ? dateTime(doc.completed_at) : live ? "In progress…" : "—"}</dd>
            </dl>
            <div>
              <div className="label" style={{ marginBottom: 10 }}>
                Processing steps {totalMs > 0 && <span className="faint">· {formatMs(totalMs)} total</span>}
              </div>
              {jobs.isLoading ? (
                <SkeletonRows rows={4} cols={2} />
              ) : current.length === 0 ? (
                <p className="faint small">{doc.status === "PENDING_UPLOAD" ? "Waiting for the file to finish uploading." : "Queued; processing will start shortly."}</p>
              ) : (
                <ol className="timeline">
                  {current.map((j, i) => {
                    const cls = j.status === "succeeded" ? "ok" : j.status === "failed" ? "bad" : "run";
                    return (
                      <li key={i} className={cls}>
                        <span className="tl-dot">{cls === "ok" ? <Check size={12} /> : cls === "bad" ? <X size={12} /> : <span className="spinner" style={{ width: 10, height: 10, borderWidth: 2 }} />}</span>
                        <div>
                          <div style={{ fontWeight: 600 }}>{STAGE_NAMES[j.stage] ?? j.stage}</div>
                          {j.error && <div className="small" style={{ color: "var(--danger)" }}>{j.error}</div>}
                          {j.attempts > 1 && <div className="small faint">{j.attempts} attempts</div>}
                        </div>
                        <span className="faint small">{formatMs(j.duration_ms)}</span>
                      </li>
                    );
                  })}
                </ol>
              )}
            </div>
          </div>
        ) : chunks.isLoading ? (
          <SkeletonRows rows={4} cols={1} />
        ) : (
          <div style={{ display: "grid", gap: 10, maxHeight: "55vh", overflowY: "auto" }}>
            {(chunks.data ?? []).map((c) => (
              <div key={c.id} className="chunk">
                <div className="chunk-head">
                  <b style={{ color: "var(--text-2)" }}>#{c.ordinal + 1}</b>
                  {c.section && <span className="ellipsis" style={{ maxWidth: 420 }}>{c.section}</span>}
                  {c.page_start && <span>p. {c.page_start}{c.page_end && c.page_end !== c.page_start ? `–${c.page_end}` : ""}</span>}
                  <span>{c.token_count} tokens</span>
                  {c.language && <span>{languageName(c.language)}</span>}
                </div>
                <pre>{c.content}</pre>
              </div>
            ))}
          </div>
        )}
      </Modal>
      <ConfirmDialog
        open={confirmDelete}
        title={`Delete "${doc.filename}"?`}
        message="It disappears from search and answers right away. The file and its index entries are then removed in the background. This can't be undone."
        confirmLabel="Delete document"
        loading={action.isPending}
        onClose={() => setConfirmDelete(false)}
        onConfirm={() => action.mutate("delete")}
      />
    </>
  );
}

/* =================================================================== access */
function AccessTab({ kb }: { kb: KnowledgeBase }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const [userId, setUserId] = useState("");
  const [access, setAccess] = useState<"viewer" | "editor">("viewer");

  const grants = useQuery({ queryKey: kbKeys.members(kb.id), queryFn: async () => (await api.get<KbMember[]>(`/knowledge-bases/${kb.id}/members`)).data });
  const members = useQuery({
    queryKey: ["members"],
    queryFn: async () => (await api.get<Member[]>("/memberships")).data,
    enabled: can("memberships:read"),
  });
  const add = useMutation({
    mutationFn: () => api.post(`/knowledge-bases/${kb.id}/members`, { user_id: userId, access }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: kbKeys.members(kb.id) });
      setUserId("");
      toast({ kind: "success", title: "Access granted" });
    },
    onError: (e) => toast({ kind: "error", title: "Couldn't grant access", description: errorMessage(e) }),
  });
  const remove = useMutation({
    mutationFn: (uid: string) => api.delete(`/knowledge-bases/${kb.id}/members/${uid}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: kbKeys.members(kb.id) });
      toast({ kind: "success", title: "Access removed" });
    },
    onError: (e) => toast({ kind: "error", title: "Couldn't remove access", description: errorMessage(e) }),
  });

  const granted = new Set((grants.data ?? []).map((g) => g.user_id));
  const candidates = (members.data ?? []).filter((m) => m.status === "active" && !granted.has(m.user_id));

  return (
    <div style={{ display: "grid", gap: 16 }}>
      {kb.visibility === "tenant" ? (
        <Alert kind="info">
          <b>Everyone in the organization can already search this knowledge base.</b> Grants below only matter for restricted knowledge bases, or to let someone upload as an editor.
        </Alert>
      ) : (
        <Alert kind="info">
          <b>Restricted:</b> only admins, the creator and the people below can see it. To everyone else it doesn't exist; it won't appear in their lists or answers.
        </Alert>
      )}
      <Card title="Give someone access">
        <div className="row" style={{ gap: 10, flexWrap: "wrap", alignItems: "flex-end" }}>
          <div className="field" style={{ flex: "1 1 240px" }}>
            <label htmlFor="grant-user">Member</label>
            <select id="grant-user" className="select" value={userId} onChange={(e) => setUserId(e.target.value)}>
              <option value="">Choose a member…</option>
              {candidates.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.name} ({m.email})
                </option>
              ))}
            </select>
          </div>
          <div className="field" style={{ flex: "0 0 230px" }}>
            <label htmlFor="grant-access">Access</label>
            <select id="grant-access" className="select" value={access} onChange={(e) => setAccess(e.target.value as "viewer" | "editor")}>
              <option value="viewer">Viewer: search and ask</option>
              <option value="editor">Editor: also upload</option>
            </select>
          </div>
          <Button icon={UserPlus} onClick={() => add.mutate()} loading={add.isPending} disabled={!userId}>
            Grant access
          </Button>
        </div>
      </Card>
      <Card flush title="People with access">
        {grants.isLoading ? (
          <SkeletonRows rows={2} cols={3} />
        ) : (grants.data ?? []).length === 0 ? (
          <EmptyState icon={Users} title="No one added yet">
            Admins and the creator always have access.
          </EmptyState>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <tbody>
                {grants.data!.map((g) => (
                  <tr key={g.user_id}>
                    <td>
                      <div className="person">
                        <Avatar name={g.name} />
                        <div>
                          <div style={{ fontWeight: 600 }}>{g.name}</div>
                          <div className="faint small">{g.email}</div>
                        </div>
                      </div>
                    </td>
                    <td>
                      <Badge tone={g.access === "editor" ? "brand" : undefined}>{g.access === "editor" ? "Editor" : "Viewer"}</Badge>
                    </td>
                    <td className="hide-sm faint">added {timeAgo(g.granted_at)}</td>
                    <td>
                      <div className="cell-actions">
                        <Button variant="danger-ghost" size="sm" loading={remove.isPending && remove.variables === g.user_id} onClick={() => remove.mutate(g.user_id)}>
                          Remove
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
    </div>
  );
}

/* ================================================================= settings */
function SettingsTab({ kb }: { kb: KnowledgeBase }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const [confirm, setConfirm] = useState(false);
  const del = useMutation({
    mutationFn: () => api.delete(`/knowledge-bases/${kb.id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: kbKeys.all });
      toast({ kind: "success", title: "Knowledge base deleted" });
      navigate("/app/knowledge-bases");
    },
    onError: (e) => toast({ kind: "error", title: "Couldn't delete", description: errorMessage(e) }),
  });
  const strategy = { structure: "Structure-aware", recursive: "Recursive", fixed: "Fixed size" }[kb.chunk_strategy];
  return (
    <div style={{ display: "grid", gap: 16 }}>
      <Card title="How documents are processed">
        <dl className="kv" style={{ margin: 0 }}>
          <dt className="faint">Splitting</dt>
          <dd style={{ margin: 0 }}>
            {strategy}, up to {kb.chunk_max_tokens} tokens per chunk with {kb.chunk_overlap_tokens} tokens overlap
          </dd>
          <dt className="faint">Embedding model</dt>
          <dd style={{ margin: 0 }} className="mono">
            {kb.embedding_model}
          </dd>
          <dt className="faint">Visibility</dt>
          <dd style={{ margin: 0 }}>{kb.visibility === "restricted" ? "Restricted to selected people" : "Everyone in the organization"}</dd>
          <dt className="faint">Created</dt>
          <dd style={{ margin: 0 }}>{dateTime(kb.created_at)}</dd>
        </dl>
      </Card>
      {can("knowledge_bases:manage") && (
        <Card title="Danger zone">
          <div className="row-between" style={{ gap: 16, flexWrap: "wrap" }}>
            <p className="muted" style={{ maxWidth: 560 }}>
              Deleting removes all {kb.document_count} documents from search immediately. Files and index entries are cleaned up in the background.
            </p>
            <Button variant="danger" icon={Trash2} onClick={() => setConfirm(true)}>
              Delete knowledge base
            </Button>
          </div>
        </Card>
      )}
      <ConfirmDialog
        open={confirm}
        title={`Delete "${kb.name}"?`}
        message={`This deletes the knowledge base and all ${kb.document_count} documents in it. This can't be undone.`}
        confirmLabel="Delete everything"
        loading={del.isPending}
        onClose={() => setConfirm(false)}
        onConfirm={() => del.mutate()}
      />
    </div>
  );
}
