import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowUp,
  BookOpen,
  Check,
  ChevronDown,
  Copy,
  FileText,
  History,
  Library,
  MessageSquare,
  Plus,
  RotateCcw,
  SearchX,
  Sparkles,
  Square,
  Trash2,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AnswerText } from "../../components/rag";
import { Badge, Button, ConfirmDialog, Dropdown, EmptyState, PageSpinner, useToast } from "../../components/ui";
import { api, errorMessage } from "../../lib/api";
import { timeAgo } from "../../lib/format";
import {
  fetchKbs,
  formatMs,
  formatNumber,
  HttpError,
  kbKeys,
  pagesLabel,
  streamChat,
  type Citation,
  type Conversation,
  type Grounding,
  type Source,
  type StoredMessage,
  type Usage,
} from "../../lib/rag";

type Stage = "retrieving" | "generating" | null;
type UiMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  state: "streaming" | "done" | "error" | "stopped";
  stage?: Stage;
  startedAt?: number;
  sources?: Source[];
  citations?: Citation[];
  grounding?: Grounding | null;
  provider?: string | null;
  model?: string | null;
  usage?: Usage | null;
  latencyMs?: number | null;
  error?: string;
  question?: string; // for retry
};

const SUGGESTIONS = [
  "Give me a short overview of what these documents cover.",
  "What are the key numbers, limits and deadlines mentioned?",
  "¿Cuáles son las reglas más importantes? (any language works)",
];

export function ChatPage() {
  const qc = useQueryClient();
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const activeId = params.get("c");
  const [scope, setScope] = useState<string[]>(() => (params.get("kb") ? [params.get("kb")!] : []));
  const [messages, setMessages] = useState<UiMessage[]>([]);
  const [input, setInput] = useState("");
  const [historyOpen, setHistoryOpen] = useState(false);
  const [deleting, setDeleting] = useState<Conversation | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const skipLoad = useRef<string | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const textarea = useRef<HTMLTextAreaElement>(null);

  const kbs = useQuery({ queryKey: kbKeys.all, queryFn: fetchKbs });
  const conversations = useQuery({
    queryKey: ["conversations"],
    queryFn: async () => (await api.get<Conversation[]>("/conversations", { params: { limit: 100 } })).data,
  });
  const streaming = messages.some((m) => m.state === "streaming");

  /* ------------------------------------------------ load a past conversation */
  useEffect(() => {
    if (!activeId) {
      setMessages([]);
      return;
    }
    if (skipLoad.current === activeId) return; // we just created it while streaming
    let cancelled = false;
    (async () => {
      try {
        const { data } = await api.get<Conversation & { messages: StoredMessage[] }>(`/conversations/${activeId}`);
        if (cancelled) return;
        setScope(data.knowledge_base_ids ?? []);
        setMessages(
          data.messages.map((m) => ({
            id: m.id,
            role: m.role,
            content: m.content,
            state: m.status === "failed" ? "error" : m.status === "interrupted" ? "stopped" : "done",
            citations: m.citations,
            grounding: m.grounding_status,
            provider: m.provider,
            model: m.model,
            usage: m.input_tokens != null ? { input_tokens: m.input_tokens, output_tokens: m.output_tokens ?? 0 } : null,
            latencyMs: m.latency_ms,
          })),
        );
        stick.current = true;
      } catch (e) {
        if (!cancelled) {
          toast({ kind: "error", title: "Couldn't open that conversation", description: errorMessage(e) });
          setParams({}, { replace: true });
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [activeId, setParams, toast]);

  // abort an in-flight answer when leaving the page
  useEffect(() => () => abortRef.current?.abort(), []);

  /* ------------------------------------------------------------- auto-scroll */
  useEffect(() => {
    const el = scroller.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [messages]);
  const onScroll = () => {
    const el = scroller.current;
    if (el) stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  };

  const patchLast = useCallback((fn: (m: UiMessage) => UiMessage) => {
    setMessages((all) => {
      const copy = [...all];
      const i = copy.length - 1;
      if (i >= 0 && copy[i]!.role === "assistant") copy[i] = fn(copy[i]!);
      return copy;
    });
  }, []);

  /* -------------------------------------------------------------------- send */
  const send = useCallback(
    async (text: string) => {
      const question = text.trim();
      if (!question || streaming) return;
      setInput("");
      stick.current = true;
      setMessages((all) => [
        ...all,
        { id: crypto.randomUUID(), role: "user", content: question, state: "done" },
        { id: crypto.randomUUID(), role: "assistant", content: "", state: "streaming", stage: "retrieving", startedAt: Date.now(), question },
      ]);
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      try {
        await streamChat(
          { message: question, conversation_id: activeId, knowledge_base_ids: scope.length ? scope : null },
          {
            onMeta: (d) => {
              if (!activeId) {
                skipLoad.current = d.conversation_id;
                setParams({ c: d.conversation_id }, { replace: true });
              }
            },
            onStatus: (stage) => patchLast((m) => ({ ...m, stage: stage as Stage })),
            onSources: (sources) => patchLast((m) => ({ ...m, sources, stage: "generating" })),
            onProvider: (p) => patchLast((m) => ({ ...m, provider: p.provider, model: p.model })),
            onToken: (t) => patchLast((m) => ({ ...m, content: m.content + t })),
            onDone: (d) =>
              patchLast((m) => ({
                ...m,
                state: "done",
                stage: null,
                content: d.answer,
                citations: d.citations,
                grounding: d.grounding_status,
                provider: d.provider,
                model: d.model,
                usage: d.usage,
                latencyMs: d.latency_ms,
              })),
            onError: (e) => patchLast((m) => ({ ...m, state: "error", stage: null, error: e.message })),
          },
          ctrl.signal,
        );
      } catch (e) {
        if ((e as Error).name === "AbortError") patchLast((m) => ({ ...m, state: "stopped", stage: null }));
        else
          patchLast((m) => ({
            ...m,
            state: "error",
            stage: null,
            error: e instanceof HttpError ? e.message : "Lost connection to the server. Check that it's running and try again.",
          }));
      } finally {
        abortRef.current = null;
        qc.invalidateQueries({ queryKey: ["conversations"] });
        textarea.current?.focus();
      }
    },
    [activeId, patchLast, qc, scope, setParams, streaming],
  );

  const newChat = () => {
    abortRef.current?.abort();
    skipLoad.current = null;
    setParams(scope.length === 1 ? { kb: scope[0]! } : {}, { replace: false });
    setMessages([]);
    setHistoryOpen(false);
    textarea.current?.focus();
  };

  const openConversation = (id: string) => {
    if (id !== activeId) {
      abortRef.current?.abort();
      skipLoad.current = null;
      setParams({ c: id });
    }
    setHistoryOpen(false);
  };

  const removeConversation = async () => {
    if (!deleting) return;
    try {
      await api.delete(`/conversations/${deleting.id}`);
      qc.invalidateQueries({ queryKey: ["conversations"] });
      if (deleting.id === activeId) newChat();
      toast({ kind: "success", title: "Conversation deleted" });
    } catch (e) {
      toast({ kind: "error", title: "Couldn't delete", description: errorMessage(e) });
    } finally {
      setDeleting(null);
    }
  };

  const kbList = useMemo(() => kbs.data ?? [], [kbs.data]);
  const readyKbs = kbList.filter((k) => k.completed_count > 0);
  const scopeLabel = useMemo(() => {
    if (!scope.length) return "All knowledge bases";
    if (scope.length === 1) return kbList.find((k) => k.id === scope[0])?.name ?? "1 knowledge base";
    return `${scope.length} knowledge bases`;
  }, [scope, kbList]);

  if (kbs.isLoading) return <PageSpinner />;
  if (!readyKbs.length)
    return (
      <div className="card">
        <EmptyState icon={Library} title="Nothing to ask about yet" action={<Link to="/app/knowledge-bases" className="btn btn-primary">Go to knowledge bases</Link>}>
          Chat answers questions from your documents. Upload at least one document to a knowledge base and wait until it shows <b>Ready</b>.
        </EmptyState>
      </div>
    );

  return (
    <>
      <div className="chat-shell fade-in">
        {/* ---------------------------------------------------- history */}
        <aside className={`chat-side ${historyOpen ? "open" : ""}`}>
          <div className="side-head">
            <Button block icon={Plus} variant="secondary" onClick={newChat}>
              New chat
            </Button>
          </div>
          <div className="conv-list">
            {conversations.isLoading ? (
              <div style={{ display: "grid", gap: 8, padding: 6 }}>
                {[0, 1, 2].map((i) => (
                  <div key={i} className="skeleton" style={{ height: 30 }} />
                ))}
              </div>
            ) : (conversations.data ?? []).length === 0 ? (
              <p className="faint small" style={{ padding: 10 }}>
                Your conversations appear here. Only you can see them.
              </p>
            ) : (
              conversations.data!.map((c) => (
                <div
                  key={c.id}
                  role="button"
                  tabIndex={0}
                  className={`conv-item ${c.id === activeId ? "active" : ""}`}
                  onClick={() => openConversation(c.id)}
                  onKeyDown={(e) => e.key === "Enter" && openConversation(c.id)}
                >
                  <MessageSquare size={14} style={{ flex: "none" }} />
                  <span style={{ minWidth: 0, flex: 1 }}>
                    <span className="ellipsis" style={{ display: "block" }}>
                      {c.title}
                    </span>
                    <span className="faint" style={{ fontSize: 11 }}>
                      {timeAgo(c.updated_at)}
                    </span>
                  </span>
                  <button
                    className="btn btn-ghost btn-sm btn-icon conv-del"
                    aria-label={`Delete conversation ${c.title}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      setDeleting(c);
                    }}
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
              ))
            )}
          </div>
        </aside>

        {/* ------------------------------------------------------- main */}
        <section className="chat-main">
          <div className="chat-top">
            <button className="btn btn-ghost btn-sm btn-icon menu-toggle" onClick={() => setHistoryOpen((o) => !o)} aria-label="Show conversations">
              <History size={16} />
            </button>
            <span className="faint small hide-sm">Answer from</span>
            <ScopePicker kbs={kbList} scope={scope} setScope={setScope} label={scopeLabel} disabled={streaming || messages.length > 0} />
            {messages.length > 0 && (
              <span className="faint small hide-sm" title="Start a new chat to change which knowledge bases are searched">
                (fixed for this chat)
              </span>
            )}
          </div>

          <div className="chat-scroll" ref={scroller} onScroll={onScroll}>
            <div className="chat-col">
              {messages.length === 0 ? (
                <div style={{ textAlign: "center", padding: "6vh 0 0" }}>
                  <div className="ai-avatar" style={{ width: 48, height: 48, margin: "0 auto 14px", borderRadius: 14 }}>
                    <Sparkles size={22} />
                  </div>
                  <h2 style={{ fontSize: 22, fontWeight: 750, letterSpacing: "-0.02em" }}>Ask your documents</h2>
                  <p className="muted" style={{ maxWidth: 520, margin: "6px auto 0" }}>
                    Answers come only from <b>{scopeLabel.toLowerCase() === "all knowledge bases" ? "the knowledge bases you can access" : scopeLabel}</b>, with numbered sources you can check. If the answer isn't there, it says so instead of guessing.
                  </p>
                  <div className="suggestions">
                    {SUGGESTIONS.map((s) => (
                      <button key={s} className="suggestion" onClick={() => send(s)}>
                        {s}
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                messages.map((m, i) =>
                  m.role === "user" ? (
                    <div key={m.id} className="msg-user fade-in">
                      {m.content}
                    </div>
                  ) : (
                    <AssistantMessage key={m.id} m={m} onRetry={i === messages.length - 1 && m.question ? () => {
                      setMessages((all) => all.slice(0, -2));
                      send(m.question!);
                    } : undefined} />
                  ),
                )
              )}
            </div>
          </div>

          <div className="composer-wrap">
            <form
              className="composer"
              onSubmit={(e) => {
                e.preventDefault();
                send(input);
              }}
            >
              <textarea
                ref={textarea}
                rows={1}
                value={input}
                maxLength={4000}
                placeholder="Ask a question in any language…"
                aria-label="Your question"
                autoFocus
                onChange={(e) => {
                  setInput(e.target.value);
                  e.target.style.height = "auto";
                  e.target.style.height = `${Math.min(e.target.scrollHeight, 180)}px`;
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    send(input);
                  }
                }}
              />
              {streaming ? (
                <Button type="button" variant="secondary" icon={Square} onClick={() => abortRef.current?.abort()} aria-label="Stop generating">
                  Stop
                </Button>
              ) : (
                <Button type="submit" className="btn-icon" disabled={!input.trim()} aria-label="Send">
                  <ArrowUp size={18} />
                </Button>
              )}
            </form>
            <div className="composer-hint">
              Enter to send · Shift+Enter for a new line
              {input.length > 3500 && ` · ${4000 - input.length} characters left`}
            </div>
          </div>
        </section>
      </div>
      <ConfirmDialog
        open={!!deleting}
        title="Delete this conversation?"
        message={`"${deleting?.title}" and its answers will be removed from your history.`}
        confirmLabel="Delete"
        onClose={() => setDeleting(null)}
        onConfirm={removeConversation}
      />
    </>
  );
}

/* ---------------------------------------------------------- scope picker */
function ScopePicker({
  kbs,
  scope,
  setScope,
  label,
  disabled,
}: {
  kbs: { id: string; name: string; completed_count: number }[];
  scope: string[];
  setScope: (s: string[]) => void;
  label: string;
  disabled: boolean;
}) {
  if (disabled)
    return (
      <span className="badge badge-brand" style={{ height: 30, padding: "0 10px" }}>
        <BookOpen size={13} /> {label}
      </span>
    );
  return (
    <Dropdown
      align="left"
      trigger={() => (
        <button className="btn btn-secondary btn-sm" aria-label="Choose knowledge bases">
          <BookOpen size={14} /> {label} <ChevronDown size={14} />
        </button>
      )}
    >
      {() => (
        <div className="scope-list">
          <button className="menu-item" onClick={() => setScope([])}>
            <span style={{ width: 16 }}>{scope.length === 0 && <Check size={15} color="var(--brand)" />}</span>
            <b>All knowledge bases</b>
          </button>
          <div className="menu-sep" />
          {kbs.map((k) => {
            const on = scope.includes(k.id);
            const empty = k.completed_count === 0;
            return (
              <button
                key={k.id}
                className="menu-item"
                disabled={empty}
                style={empty ? { opacity: 0.5, cursor: "not-allowed" } : undefined}
                onClick={() => setScope(on ? scope.filter((x) => x !== k.id) : [...scope, k.id])}
                title={empty ? "No ready documents yet" : undefined}
              >
                <span style={{ width: 16 }}>{on && <Check size={15} color="var(--brand)" />}</span>
                <span className="ellipsis" style={{ flex: 1 }}>
                  {k.name}
                </span>
                <span className="faint small">{k.completed_count}</span>
              </button>
            );
          })}
        </div>
      )}
    </Dropdown>
  );
}

/* ------------------------------------------------------- assistant bubble */
function AssistantMessage({ m, onRetry }: { m: UiMessage; onRetry?: () => void }) {
  const [active, setActive] = useState<number | null>(null);
  const [copied, setCopied] = useState(false);
  const refs = useRef<Record<number, HTMLDetailsElement | null>>({});
  const elapsed = useElapsed(m.state === "streaming" ? m.startedAt : undefined);

  const cited = useMemo(() => {
    // the final citations (validated by the server) win; while streaming show retrieved sources
    const bySource = new Map((m.sources ?? []).map((s) => [s.marker, s]));
    if (m.citations?.length)
      return m.citations.map((c) => ({ ...c, snippet: bySource.get(c.marker)?.snippet }));
    return [];
  }, [m.citations, m.sources]);

  const openCite = (n: number) => {
    setActive(n);
    const el = refs.current[n];
    if (el) {
      el.open = true;
      el.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  };

  const abstained = m.grounding === "abstained";
  return (
    <div className="msg-ai fade-in">
      <span className="ai-avatar" aria-hidden>
        <Sparkles size={15} />
      </span>
      <div style={{ minWidth: 0 }}>
        {m.state === "streaming" && !m.content ? (
          <div className="thinking" aria-live="polite">
            <div className="think-step">
              {m.stage === "retrieving" ? <span className="spinner" /> : <Check size={14} color="var(--success)" />}
              {m.stage === "retrieving" ? "Searching your documents and ranking the best passages…" : `Found ${m.sources?.length ?? 0} relevant passages`}
            </div>
            <div className={`think-step ${m.stage === "generating" ? "" : "pending"}`}>
              {m.stage === "generating" ? <span className="spinner" /> : <span style={{ width: 14 }} />}
              Writing the answer
            </div>
            <div className="faint small">{elapsed}s</div>
          </div>
        ) : abstained ? (
          <div className="not-found">
            <SearchX size={18} style={{ flex: "none", marginTop: 2 }} />
            <div>
              <div style={{ fontWeight: 650, color: "var(--text)" }}>Not found in your documents</div>
              <div style={{ marginTop: 2 }}>{m.content}</div>
              <div className="small faint" style={{ marginTop: 6 }}>
                Try different words, or include other knowledge bases in a new chat.
              </div>
            </div>
          </div>
        ) : (
          <AnswerText text={hideMarker(m.content)} streaming={m.state === "streaming"} onCite={openCite} activeCite={active} />
        )}

        {m.state === "error" && (
          <div className="alert alert-error" style={{ marginTop: 8 }}>
            <AlertTriangle size={16} />
            <div style={{ flex: 1 }}>{m.error ?? "Something went wrong while answering."}</div>
            {onRetry && (
              <Button size="sm" variant="secondary" icon={RotateCcw} onClick={onRetry}>
                Try again
              </Button>
            )}
          </div>
        )}
        {m.state === "stopped" && (
          <div className="small faint" style={{ marginTop: 6 }}>
            Stopped.{" "}
            {onRetry && (
              <button className="btn btn-ghost btn-sm" onClick={onRetry}>
                <RotateCcw size={13} /> Ask again
              </button>
            )}
          </div>
        )}

        {m.state === "done" && (m.grounding === "partially_supported" || m.grounding === "unsupported") && (
          <div className="small" style={{ color: "var(--warning)", marginTop: 8, display: "flex", gap: 6, alignItems: "center" }}>
            <AlertTriangle size={14} />
            {m.grounding === "unsupported" ? "This answer couldn't be matched to the sources. Check them before relying on it." : "Parts of this answer are only partly supported by the sources. Check the cited passages."}
          </div>
        )}

        {cited.length > 0 && (
          <div className="sources">
            {cited.map((c) => (
              <details
                key={c.marker}
                ref={(el) => {
                  refs.current[c.marker] = el;
                }}
                className={`source-card ${active === c.marker ? "on" : ""}`}
                onToggle={(e) => (e.currentTarget.open ? setActive(c.marker) : active === c.marker && setActive(null))}
              >
                <summary>
                  <span className="source-num">{c.marker}</span>
                  <FileText size={14} className="faint" style={{ flex: "none" }} />
                  <span className="ellipsis" style={{ fontWeight: 600 }}>
                    {c.document_name}
                  </span>
                  <span className="faint small ellipsis" style={{ flex: "1 1 auto", minWidth: 0 }}>
                    {[pagesLabel(c.page_start, c.page_end), c.section].filter(Boolean).join(" · ")}
                  </span>
                </summary>
                {c.snippet ? <p className="source-text">{c.snippet}{c.snippet.length >= 400 ? "…" : ""}</p> : <p className="faint small" style={{ marginTop: 6 }}>Open the document from its knowledge base to read the full passage.</p>}
              </details>
            ))}
          </div>
        )}

        {m.state === "done" && (
          <div className="msg-foot">
            <button
              className="btn btn-ghost btn-sm"
              onClick={async () => {
                await navigator.clipboard.writeText(m.content);
                setCopied(true);
                setTimeout(() => setCopied(false), 1500);
              }}
            >
              {copied ? <Check size={13} /> : <Copy size={13} />} {copied ? "Copied" : "Copy"}
            </button>
            {m.latencyMs != null && <span>{formatMs(m.latencyMs)}</span>}
            {m.usage && (
              <span title="Tokens used for search, ranking and the answer">
                {formatNumber(m.usage.input_tokens + m.usage.output_tokens)} tokens
              </span>
            )}
            {m.model && <Badge>{m.model}</Badge>}
          </div>
        )}
      </div>
    </div>
  );
}

function useElapsed(start?: number) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!start) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [start]);
  return start ? Math.max(0, Math.round((now - start) / 1000)) : 0;
}

/** The model's internal "[NO_ANSWER]" marker (or a half-streamed piece of it) is never shown. */
function hideMarker(text: string) {
  return text.replace(/\s*\[NO_ANSWER\]\s*/g, " ").replace(/\[(?:N(?:O(?:_(?:A(?:N(?:S(?:W(?:E(?:R)?)?)?)?)?)?)?)?)?$/, "").trim();
}
