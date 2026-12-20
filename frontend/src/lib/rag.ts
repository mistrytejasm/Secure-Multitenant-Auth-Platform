import { api, API_BASE, refreshAccessToken, tokenStore } from "./api";

/* ------------------------------------------------------------------ types */
export type KnowledgeBase = {
  id: string;
  name: string;
  description: string | null;
  visibility: "tenant" | "restricted";
  chunk_strategy: "structure" | "recursive" | "fixed";
  chunk_max_tokens: number;
  chunk_overlap_tokens: number;
  embedding_model: string;
  created_at: string;
  document_count: number;
  completed_count: number;
  total_bytes: number;
};

export type DocStatus =
  | "PENDING_UPLOAD"
  | "QUEUED"
  | "VALIDATING"
  | "EXTRACTING"
  | "CHUNKING"
  | "EMBEDDING"
  | "INDEXING"
  | "COMPLETED"
  | "FAILED"
  | "DELETING"
  | "DELETED";

export type RagDocument = {
  id: string;
  knowledge_base_id: string;
  filename: string;
  file_type: string;
  size_bytes: number | null;
  declared_size_bytes: number;
  status: DocStatus;
  current_version: number;
  language: string | null;
  languages: Record<string, number> | null;
  page_count: number | null;
  ocr_pages: number | null;
  chunk_count: number | null;
  coverage_ratio: number | null;
  error_code: string | null;
  error_message: string | null;
  attempts: number;
  created_at: string;
  queued_at: string | null;
  completed_at: string | null;
};

export type IngestionJob = {
  version: number;
  stage: string;
  status: string;
  attempts: number;
  duration_ms: number | null;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
  details: Record<string, unknown> | null;
};

export type ChunkRow = {
  id: string;
  ordinal: number;
  content: string;
  token_count: number;
  page_start: number | null;
  page_end: number | null;
  section: string | null;
  language: string | null;
};

export type Source = {
  marker: number;
  chunk_id: string;
  document_id: string;
  document_name: string;
  page_start: number | null;
  page_end: number | null;
  section: string | null;
  snippet: string;
  scores: { dense: number | null; sparse: number | null; rrf: number; rerank: number | null };
};

export type Citation = {
  marker: number;
  chunk_id: string;
  document_id: string;
  document_name: string;
  page_start: number | null;
  page_end: number | null;
  section: string | null;
  score?: number | null;
};

export type Grounding = "supported" | "partially_supported" | "unsupported" | "abstained";

export type Usage = {
  input_tokens: number;
  output_tokens: number;
  total_tokens?: number;
  by_operation?: Record<string, { input_tokens: number; output_tokens: number; provider?: string; model?: string }>;
};

export type ChatDone = {
  message_id: string;
  conversation_id: string;
  answer: string;
  citations: Citation[];
  grounding_status: Grounding;
  provider: string | null;
  model: string | null;
  usage: Usage;
  latency_ms: number;
};

export type Conversation = {
  id: string;
  title: string;
  knowledge_base_ids: string[];
  created_at: string;
  updated_at: string;
};

export type StoredMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  status: string;
  grounding_status: Grounding | null;
  provider: string | null;
  model: string | null;
  input_tokens: number | null;
  output_tokens: number | null;
  latency_ms: number | null;
  created_at: string;
  citations: Citation[];
};

export type KbMember = { user_id: string; name: string; email: string; access: "viewer" | "editor"; granted_at: string };

/* ------------------------------------------------------------- statuses */
export const PIPELINE: { status: DocStatus; label: string }[] = [
  { status: "QUEUED", label: "Queued" },
  { status: "VALIDATING", label: "Checking file" },
  { status: "EXTRACTING", label: "Reading text" },
  { status: "CHUNKING", label: "Splitting" },
  { status: "EMBEDDING", label: "Embedding" },
  { status: "INDEXING", label: "Indexing" },
];

export const PROCESSING: DocStatus[] = ["QUEUED", "VALIDATING", "EXTRACTING", "CHUNKING", "EMBEDDING", "INDEXING"];

export function isProcessing(s: DocStatus) {
  return PROCESSING.includes(s);
}

/** 0-100 progress through the pipeline (for the per-document bar). */
export function pipelinePercent(s: DocStatus): number {
  if (s === "COMPLETED") return 100;
  if (s === "PENDING_UPLOAD") return 0;
  const i = PIPELINE.findIndex((p) => p.status === s);
  return i < 0 ? 0 : Math.round(((i + 0.5) / PIPELINE.length) * 100);
}

export function statusLabel(s: DocStatus): string {
  if (s === "COMPLETED") return "Ready";
  if (s === "FAILED") return "Failed";
  if (s === "PENDING_UPLOAD") return "Waiting for upload";
  if (s === "DELETING") return "Deleting";
  return PIPELINE.find((p) => p.status === s)?.label ?? s;
}

/* ------------------------------------------------------------------ files */
const CONTENT_TYPES: Record<string, string> = {
  pdf: "application/pdf",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  txt: "text/plain",
  text: "text/plain",
  md: "text/markdown",
  markdown: "text/markdown",
  html: "text/html",
  htm: "text/html",
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  tif: "image/tiff",
  tiff: "image/tiff",
  webp: "image/webp",
};
export const ACCEPT = Object.keys(CONTENT_TYPES).map((e) => `.${e}`).join(",");
export const MAX_FILE_BYTES = 50 * 1024 * 1024;

export function extOf(name: string) {
  const i = name.lastIndexOf(".");
  return i < 0 ? "" : name.slice(i + 1).toLowerCase();
}

/** Browsers report "" for .md and some others, so the type comes from the extension. */
export function contentTypeFor(file: File): string | null {
  return CONTENT_TYPES[extOf(file.name)] ?? null;
}

export function formatBytes(n: number | null | undefined): string {
  if (n == null) return "—";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(n < 10240 ? 1 : 0)} KB`;
  if (n < 1024 ** 3) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 ** 3).toFixed(2)} GB`;
}

export function formatNumber(n: number | null | undefined): string {
  return n == null ? "—" : n.toLocaleString();
}

export function formatMs(ms: number | null | undefined): string {
  if (ms == null) return "—";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(ms < 10000 ? 1 : 0)} s`;
}

const LANGS: Record<string, string> = {
  en: "English",
  hi: "Hindi",
  gu: "Gujarati",
  "zh-cn": "Chinese",
  zh: "Chinese",
  "zh-tw": "Chinese (Trad.)",
  ja: "Japanese",
  es: "Spanish",
  fr: "French",
  de: "German",
  ar: "Arabic",
  mr: "Marathi",
  ta: "Tamil",
  te: "Telugu",
  bn: "Bengali",
  pt: "Portuguese",
  ru: "Russian",
  ko: "Korean",
  it: "Italian",
};
export function languageName(code: string | null | undefined): string {
  if (!code) return "—";
  return LANGS[code.toLowerCase()] ?? code;
}

export function pagesLabel(a: number | null, b: number | null): string | null {
  if (!a) return null;
  return a === b || !b ? `p. ${a}` : `pp. ${a}–${b}`;
}

/** PUT a file to its presigned URL with progress (fetch can't report upload progress). */
export function putWithProgress(
  url: string,
  file: File,
  headers: Record<string, string>,
  onProgress: (fraction: number) => void,
  signal?: AbortSignal,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    Object.entries(headers).forEach(([k, v]) => xhr.setRequestHeader(k, v));
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => (xhr.status >= 200 && xhr.status < 300 ? resolve() : reject(new Error(`Upload failed (${xhr.status})`)));
    xhr.onerror = () => reject(new Error("Upload failed: storage server unreachable"));
    xhr.onabort = () => reject(new DOMException("Aborted", "AbortError"));
    signal?.addEventListener("abort", () => xhr.abort());
    xhr.send(file);
  });
}

/* ------------------------------------------------------------ chat stream */
export type StreamHandlers = {
  onMeta?: (d: { conversation_id: string; message_id: string }) => void;
  onStatus?: (stage: string) => void;
  onSources?: (s: Source[]) => void;
  onProvider?: (d: { provider: string; model: string; fallback?: boolean }) => void;
  onToken?: (text: string) => void;
  onDone?: (d: ChatDone) => void;
  onError?: (d: { code: string; message: string }) => void;
};

export class HttpError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function errorText(r: Response): Promise<string> {
  try {
    const body = await r.json();
    if (typeof body?.detail === "string") return body.detail;
    if (Array.isArray(body?.detail) && body.detail[0]?.msg) return body.detail[0].msg;
  } catch {
    /* not JSON */
  }
  if (r.status === 429) return "You're sending questions too quickly. Wait a moment and try again.";
  return `Request failed (${r.status}).`;
}

/**
 * POST /chat/stream and dispatch Server-Sent Events. Uses fetch (EventSource
 * can't POST or send an Authorization header). On a 401 the access token is
 * refreshed once through the shared single-flight refresh.
 */
export async function streamChat(
  body: { message: string; conversation_id?: string | null; knowledge_base_ids?: string[] | null },
  h: StreamHandlers,
  signal: AbortSignal,
): Promise<void> {
  const send = () =>
    fetch(`${API_BASE}/chat/stream`, {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        ...(tokenStore.get() ? { Authorization: `Bearer ${tokenStore.get()}` } : {}),
      },
      body: JSON.stringify(body),
      signal,
    });
  let r = await send();
  if (r.status === 401 && (await refreshAccessToken())) r = await send();
  if (!r.ok || !r.body) throw new HttpError(r.status, await errorText(r));

  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += value;
    let sep: number;
    while ((sep = buf.indexOf("\n\n")) >= 0) {
      const raw = buf.slice(0, sep);
      buf = buf.slice(sep + 2);
      let event = "message";
      const data: string[] = [];
      for (const line of raw.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (!data.length) continue;
      const d = JSON.parse(data.join("\n"));
      if (event === "meta") h.onMeta?.(d);
      else if (event === "status") h.onStatus?.(d.stage);
      else if (event === "sources") h.onSources?.(d);
      else if (event === "provider") h.onProvider?.(d);
      else if (event === "token") h.onToken?.(d.text);
      else if (event === "done") h.onDone?.(d);
      else if (event === "error") h.onError?.(d);
    }
  }
}

/* -------------------------------------------------------------- queries */
export const kbKeys = {
  all: ["knowledge-bases"] as const,
  one: (id: string) => ["knowledge-bases", id] as const,
  docs: (id: string) => ["knowledge-bases", id, "documents"] as const,
  members: (id: string) => ["knowledge-bases", id, "members"] as const,
};

export const fetchKbs = async () => (await api.get<KnowledgeBase[]>("/knowledge-bases")).data;
