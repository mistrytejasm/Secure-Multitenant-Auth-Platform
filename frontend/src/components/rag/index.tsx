import { AlertCircle, CheckCircle2, Clock, Loader2 } from "lucide-react";
import { Fragment, type ReactNode } from "react";
import { Badge } from "../ui";
import { extOf, isProcessing, PIPELINE, statusLabel, type DocStatus } from "../../lib/rag";

/* ------------------------------------------------------------- file icon */
const FILE_COLORS: Record<string, string> = {
  pdf: "#e5484d",
  docx: "#2f6fec",
  txt: "#64748b",
  text: "#64748b",
  md: "#0f766e",
  markdown: "#0f766e",
  html: "#ea580c",
  htm: "#ea580c",
  png: "#8b5cf6",
  jpg: "#8b5cf6",
  jpeg: "#8b5cf6",
  tif: "#8b5cf6",
  tiff: "#8b5cf6",
  webp: "#8b5cf6",
};

export function FileIcon({ name }: { name: string }) {
  const ext = extOf(name) || "file";
  return (
    <span className="file-icon" style={{ background: FILE_COLORS[ext] ?? "#94a3b8" }} aria-hidden>
      {ext.slice(0, 4)}
    </span>
  );
}

/* ---------------------------------------------------------- status badge */
export function DocStatusBadge({ status }: { status: DocStatus }) {
  if (status === "COMPLETED")
    return (
      <Badge tone="success">
        <CheckCircle2 size={12} /> Ready
      </Badge>
    );
  if (status === "FAILED")
    return (
      <Badge tone="danger">
        <AlertCircle size={12} /> Failed
      </Badge>
    );
  if (status === "PENDING_UPLOAD")
    return (
      <Badge tone="warning">
        <Clock size={12} /> Waiting for upload
      </Badge>
    );
  if (isProcessing(status))
    return (
      <Badge tone="brand">
        <Loader2 size={12} className="spin" /> {statusLabel(status)}
      </Badge>
    );
  return <Badge>{statusLabel(status)}</Badge>;
}

/** Six small segments: one per pipeline stage, the current one pulsing. */
export function StepsLine({ status }: { status: DocStatus }) {
  const idx = PIPELINE.findIndex((p) => p.status === status);
  return (
    <div className="steps-line" aria-label={`Processing: ${statusLabel(status)}`}>
      {PIPELINE.map((p, i) => (
        <span key={p.status} title={p.label} className={i < idx ? "done" : i === idx ? "current" : ""} />
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ tabs */
export function Tabs<T extends string>({
  value,
  onChange,
  tabs,
}: {
  value: T;
  onChange: (v: T) => void;
  tabs: { id: T; label: ReactNode; count?: number; hidden?: boolean }[];
}) {
  return (
    <div className="tabs" role="tablist">
      {tabs
        .filter((t) => !t.hidden)
        .map((t) => (
          <button key={t.id} role="tab" className="tab" aria-selected={value === t.id} onClick={() => onChange(t.id)}>
            {t.label}
            {t.count != null && <span className="count">{t.count}</span>}
          </button>
        ))}
    </div>
  );
}

/* ------------------------------------------------------ answer renderer */
/**
 * Renders the model's answer: paragraphs, bullet/numbered lists, **bold**,
 * `code`, fenced code blocks and [n] citation markers. Builds React elements
 * (never innerHTML), so text from documents can't inject markup.
 */
export function AnswerText({
  text,
  onCite,
  activeCite,
  streaming,
}: {
  text: string;
  onCite?: (n: number) => void;
  activeCite?: number | null;
  streaming?: boolean;
}) {
  const blocks = parseBlocks(text);
  return (
    <div className={`md ${streaming ? "cursor" : ""}`}>
      {blocks.map((b, i) => {
        if (b.kind === "code")
          return (
            <pre key={i}>
              <code>{b.text}</code>
            </pre>
          );
        if (b.kind === "ul" || b.kind === "ol") {
          const L = b.kind;
          return (
            <L key={i}>
              {b.items.map((it, j) => (
                <li key={j}>{inline(it, onCite, activeCite)}</li>
              ))}
            </L>
          );
        }
        return b.kind === "p" ? <p key={i}>{inline(b.text, onCite, activeCite)}</p> : null;
      })}
    </div>
  );
}

type Block = { kind: "p"; text: string } | { kind: "code"; text: string } | { kind: "ul" | "ol"; items: string[] };

function parseBlocks(src: string): Block[] {
  const out: Block[] = [];
  const lines = src.replace(/\r\n/g, "\n").split("\n");
  let para: string[] = [];
  const flush = () => {
    if (para.length) out.push({ kind: "p", text: para.join(" ") });
    para = [];
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]!;
    if (line.trim().startsWith("```")) {
      flush();
      const code: string[] = [];
      i++;
      while (i < lines.length && !lines[i]!.trim().startsWith("```")) code.push(lines[i++]!);
      out.push({ kind: "code", text: code.join("\n") });
      continue;
    }
    const ul = line.match(/^\s*[-*•]\s+(.*)$/);
    const ol = line.match(/^\s*\d+[.)]\s+(.*)$/);
    if (ul || ol) {
      flush();
      const kind = ul ? "ul" : "ol";
      const last = out[out.length - 1];
      const item = (ul ?? ol)![1]!;
      if (last && last.kind === kind) last.items.push(item);
      else out.push({ kind, items: [item] });
      continue;
    }
    if (!line.trim()) flush();
    else para.push(line.trim());
  }
  flush();
  return out;
}

function inline(text: string, onCite?: (n: number) => void, active?: number | null): ReactNode {
  // split on **bold**, `code` and [n] / [1][2] / [1, 2]
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`|\[\d{1,3}(?:\s*,\s*\d{1,3})*\])/g);
  return parts.map((p, i) => {
    if (!p) return null;
    if (p.startsWith("**") && p.endsWith("**")) return <strong key={i}>{p.slice(2, -2)}</strong>;
    if (p.startsWith("`") && p.endsWith("`")) return <code key={i}>{p.slice(1, -1)}</code>;
    const m = p.match(/^\[(\d{1,3}(?:\s*,\s*\d{1,3})*)\]$/);
    if (m) {
      const nums = m[1]!.split(",").map((x) => Number(x.trim()));
      return (
        <Fragment key={i}>
          {nums.map((n) => (
            <button
              key={n}
              type="button"
              className={`cite ${active === n ? "on" : ""}`}
              onClick={() => onCite?.(n)}
              aria-label={`Show source ${n}`}
            >
              {n}
            </button>
          ))}
        </Fragment>
      );
    }
    return <Fragment key={i}>{p}</Fragment>;
  });
}
