import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, FileText, HardDrive, Library, Lock, Plus, Users } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import { Alert, Badge, Button, EmptyState, Field, Modal, useToast } from "../../components/ui";
import { api, errorMessage } from "../../lib/api";
import { colorFor, timeAgo } from "../../lib/format";
import { fetchKbs, formatBytes, kbKeys, type KnowledgeBase } from "../../lib/rag";

export function KnowledgeBasesPage() {
  const { can } = useAuth();
  const [createOpen, setCreateOpen] = useState(false);
  const kbs = useQuery({ queryKey: kbKeys.all, queryFn: fetchKbs });
  const canCreate = can("knowledge_bases:create");

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Knowledge bases</h1>
          <p>Collections of documents your team can search and ask questions about.</p>
        </div>
        {canCreate && (
          <Button icon={Plus} onClick={() => setCreateOpen(true)}>
            New knowledge base
          </Button>
        )}
      </div>

      {kbs.isLoading ? (
        <div className="kb-grid">
          {[0, 1, 2].map((i) => (
            <div key={i} className="card" style={{ padding: 18, display: "grid", gap: 12 }}>
              <div className="skeleton" style={{ width: 38, height: 38, borderRadius: 10 }} />
              <div className="skeleton" style={{ height: 14, width: "60%" }} />
              <div className="skeleton" style={{ height: 12 }} />
              <div className="skeleton" style={{ height: 12, width: "40%" }} />
            </div>
          ))}
        </div>
      ) : kbs.isError ? (
        <Alert>{errorMessage(kbs.error)}</Alert>
      ) : kbs.data!.length === 0 ? (
        <div className="card">
          <EmptyState
            icon={Library}
            title="No knowledge bases yet"
            action={
              canCreate ? (
                <Button icon={Plus} onClick={() => setCreateOpen(true)}>
                  Create your first knowledge base
                </Button>
              ) : undefined
            }
          >
            {canCreate
              ? "Create one, upload PDFs, Word files, web pages, text or images, then ask questions in any language."
              : "Nothing has been shared with you yet. Ask an admin to create a knowledge base or give you access."}
          </EmptyState>
        </div>
      ) : (
        <div className="kb-grid">
          {kbs.data!.map((kb) => (
            <KbCard key={kb.id} kb={kb} />
          ))}
          {canCreate && (
            <button className="card kb-card kb-new" onClick={() => setCreateOpen(true)}>
              <Plus size={22} />
              <b>New knowledge base</b>
            </button>
          )}
        </div>
      )}

      {createOpen && <CreateKbModal onClose={() => setCreateOpen(false)} />}
    </>
  );
}

function KbCard({ kb }: { kb: KnowledgeBase }) {
  const processing = kb.document_count - kb.completed_count;
  return (
    <Link to={`/app/knowledge-bases/${kb.id}`} className="card kb-card fade-in">
      <div className="row-between">
        <span className="kb-icon" style={{ background: colorFor(kb.name) }}>
          <BookOpen size={19} />
        </span>
        {kb.visibility === "restricted" ? (
          <Badge>
            <Lock size={11} /> Restricted
          </Badge>
        ) : (
          <Badge>
            <Users size={11} /> Everyone
          </Badge>
        )}
      </div>
      <div>
        <h3 className="ellipsis">{kb.name}</h3>
        <p className="desc">{kb.description || "No description"}</p>
      </div>
      <div className="kb-meta">
        <span>
          <FileText size={13} /> {kb.completed_count} {kb.completed_count === 1 ? "document" : "documents"}
        </span>
        <span>
          <HardDrive size={13} /> {formatBytes(kb.total_bytes)}
        </span>
        {processing > 0 && <Badge tone="brand">{processing} not ready</Badge>}
      </div>
      <div className="faint small">Created {timeAgo(kb.created_at)}</div>
    </Link>
  );
}

const STRATEGIES = [
  { id: "structure", title: "Structure-aware", text: "Follows headings and keeps tables whole. Best for most documents." },
  { id: "recursive", title: "Recursive", text: "Splits by paragraphs, then sentences. Ignores headings." },
  { id: "fixed", title: "Fixed size", text: "Equal token windows. Simplest baseline." },
] as const;

function CreateKbModal({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [visibility, setVisibility] = useState<"tenant" | "restricted">("tenant");
  const [strategy, setStrategy] = useState<(typeof STRATEGIES)[number]["id"]>("structure");
  const [advanced, setAdvanced] = useState(false);
  const [error, setError] = useState("");

  const create = useMutation({
    mutationFn: async () =>
      (
        await api.post<KnowledgeBase>("/knowledge-bases", {
          name: name.trim(),
          description: description.trim() || null,
          visibility,
          chunk_strategy: strategy,
        })
      ).data,
    onSuccess: (kb) => {
      qc.invalidateQueries({ queryKey: kbKeys.all });
      toast({ kind: "success", title: "Knowledge base created", description: "Now add some documents." });
      navigate(`/app/knowledge-bases/${kb.id}`);
    },
    onError: (e) => setError(errorMessage(e)),
  });

  return (
    <Modal
      open
      onClose={onClose}
      title="New knowledge base"
      description="Group related documents, for example an HR handbook or product manuals."
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={() => create.mutate()} loading={create.isPending} disabled={!name.trim()}>
            Create
          </Button>
        </>
      }
    >
      <form
        className="form-stack"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) create.mutate();
        }}
      >
        {error && <Alert>{error}</Alert>}
        <Field label="Name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. HR policies" maxLength={120} autoFocus />
        <div className="field">
          <label htmlFor="kb-desc">
            Description <span className="faint">(optional)</span>
          </label>
          <textarea
            id="kb-desc"
            className="textarea"
            rows={2}
            value={description}
            maxLength={2000}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="What's in it and who it's for"
          />
        </div>
        <div className="field">
          <span className="label">Who can see it</span>
          <div className="option-cards">
            <button type="button" className="option-card" aria-pressed={visibility === "tenant"} onClick={() => setVisibility("tenant")}>
              <b>
                <Users size={14} /> Everyone in the organization
              </b>
              <span>All members can search and ask questions.</span>
            </button>
            <button type="button" className="option-card" aria-pressed={visibility === "restricted"} onClick={() => setVisibility("restricted")}>
              <b>
                <Lock size={14} /> Restricted
              </b>
              <span>Only you, admins and people you add.</span>
            </button>
          </div>
        </div>
        <div>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setAdvanced((a) => !a)} aria-expanded={advanced}>
            {advanced ? "Hide" : "Show"} advanced settings
          </button>
          {advanced && (
            <div className="field" style={{ marginTop: 8 }}>
              <span className="label">How documents are split into searchable pieces</span>
              <div className="option-cards">
                {STRATEGIES.map((s) => (
                  <button key={s.id} type="button" className="option-card" aria-pressed={strategy === s.id} onClick={() => setStrategy(s.id)}>
                    <b>{s.title}</b>
                    <span>{s.text}</span>
                  </button>
                ))}
              </div>
              <span className="hint">This can't be changed later without reprocessing the documents.</span>
            </div>
          )}
        </div>
      </form>
    </Modal>
  );
}
