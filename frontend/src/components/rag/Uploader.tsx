import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, CloudUpload, Copy, X, XCircle } from "lucide-react";
import { useCallback, useRef, useState, type DragEvent } from "react";
import { api, errorMessage } from "../../lib/api";
import {
  ACCEPT,
  contentTypeFor,
  formatBytes,
  kbKeys,
  MAX_FILE_BYTES,
  putWithProgress,
} from "../../lib/rag";
import { useToast } from "../ui";
import { FileIcon } from "./index";

type RowState = "hashing" | "registering" | "uploading" | "verifying" | "done" | "duplicate" | "error";
type Row = { id: string; file: File; state: RowState; progress: number; error?: string };

type BatchItem = {
  client_ref: string;
  status: "upload_required" | "rejected" | "duplicate";
  error?: string;
  document_id?: string;
  upload?: { url: string; headers: Record<string, string> };
};

const PARALLEL_UPLOADS = 3;

async function sha256(file: File): Promise<string | undefined> {
  if (!crypto?.subtle) return undefined;
  const buf = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/**
 * Upload flow (the file bytes never pass through the API server):
 *   1. check type/size in the browser, hash the file (lets the server spot duplicates)
 *   2. POST /knowledge-bases/{id}/batches  -> one presigned PUT URL per file
 *   3. PUT each file straight to object storage, 3 at a time, with progress
 *   4. POST /batches/{id}/complete         -> server verifies the files and queues processing
 */
export function Uploader({ kbId }: { kbId: string }) {
  const qc = useQueryClient();
  const toast = useToast();
  const input = useRef<HTMLInputElement>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [drag, setDrag] = useState(false);

  const patch = useCallback((id: string, p: Partial<Row>) => {
    setRows((all) => all.map((r) => (r.id === id ? { ...r, ...p } : r)));
  }, []);

  const start = useCallback(
    async (files: File[]) => {
      if (!files.length) return;
      const fresh: Row[] = files.map((file) => ({ id: crypto.randomUUID(), file, state: "hashing", progress: 0 }));
      setRows((all) => [...fresh, ...all.filter((r) => r.state !== "done")]);

      // 1. local checks: give instant feedback instead of a round trip
      const valid: Row[] = [];
      for (const r of fresh) {
        if (!contentTypeFor(r.file)) patch(r.id, { state: "error", error: "This file type isn't supported." });
        else if (r.file.size === 0) patch(r.id, { state: "error", error: "The file is empty." });
        else if (r.file.size > MAX_FILE_BYTES) patch(r.id, { state: "error", error: `Larger than ${formatBytes(MAX_FILE_BYTES)}.` });
        else valid.push(r);
      }
      if (!valid.length) return;

      const hashes = await Promise.all(valid.map((r) => sha256(r.file).catch(() => undefined)));
      valid.forEach((r) => patch(r.id, { state: "registering" }));

      // 2. register the batch
      let batch: { batch_id: string; items: BatchItem[] };
      try {
        batch = (
          await api.post(
            `/knowledge-bases/${kbId}/batches`,
            {
              files: valid.map((r, i) => ({
                client_ref: r.id,
                filename: r.file.name,
                size_bytes: r.file.size,
                content_type: contentTypeFor(r.file),
                ...(hashes[i] ? { sha256: hashes[i] } : {}),
              })),
            },
            { headers: { "Idempotency-Key": crypto.randomUUID() } },
          )
        ).data;
      } catch (e) {
        const msg = errorMessage(e);
        valid.forEach((r) => patch(r.id, { state: "error", error: msg }));
        return;
      }

      // 3. upload to storage
      const toUpload: { row: Row; item: BatchItem }[] = [];
      for (const item of batch.items) {
        const row = valid.find((r) => r.id === item.client_ref);
        if (!row) continue;
        if (item.status === "rejected") patch(row.id, { state: "error", error: item.error });
        else if (item.status === "duplicate") patch(row.id, { state: "duplicate" });
        else toUpload.push({ row, item });
      }
      const uploaded: string[] = [];
      let next = 0;
      const worker = async () => {
        while (next < toUpload.length) {
          const { row, item } = toUpload[next++]!;
          patch(row.id, { state: "uploading" });
          try {
            await putWithProgress(item.upload!.url, row.file, item.upload!.headers, (f) => patch(row.id, { progress: f }));
            patch(row.id, { state: "verifying", progress: 1 });
            uploaded.push(item.document_id!);
          } catch (e) {
            patch(row.id, { state: "error", error: (e as Error).message });
          }
        }
      };
      await Promise.all(Array.from({ length: Math.min(PARALLEL_UPLOADS, toUpload.length) }, worker));
      if (!uploaded.length) return;

      // 4. verify + queue
      try {
        const res = (
          await api.post<{ queued: string[]; failed: { document_id: string; error: string }[] }>(
            `/batches/${batch.batch_id}/complete`,
            { document_ids: uploaded },
          )
        ).data;
        for (const { row, item } of toUpload) {
          const failed = res.failed.find((f) => f.document_id === item.document_id);
          if (failed) patch(row.id, { state: "error", error: failed.error });
          else if (res.queued.includes(item.document_id!)) patch(row.id, { state: "done" });
        }
        if (res.queued.length)
          toast({
            kind: "success",
            title: `${res.queued.length} ${res.queued.length === 1 ? "file" : "files"} uploaded`,
            description: "Processing has started. You can keep working; status updates live below.",
          });
      } catch (e) {
        toast({ kind: "error", title: "Upload couldn't be finished", description: errorMessage(e) });
      }
      qc.invalidateQueries({ queryKey: kbKeys.docs(kbId) });
      qc.invalidateQueries({ queryKey: kbKeys.all });
      // successful rows fade out once the documents table shows them
      setTimeout(() => setRows((all) => all.filter((r) => r.state !== "done")), 2500);
    },
    [kbId, patch, qc, toast],
  );

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDrag(false);
    start([...e.dataTransfer.files]);
  };

  return (
    <div style={{ display: "grid", gap: 12 }}>
      <div
        className={`dropzone ${drag ? "active" : ""}`}
        role="button"
        tabIndex={0}
        onClick={() => input.current?.click()}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), input.current?.click())}
        onDragOver={(e) => {
          e.preventDefault();
          setDrag(true);
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={onDrop}
        aria-label="Upload documents"
      >
        <div className="dz-icon">
          <CloudUpload size={22} />
        </div>
        <h4>{drag ? "Drop to upload" : "Drop files here or click to browse"}</h4>
        <p>PDF, Word (.docx), text, Markdown, HTML, and images (PNG, JPEG, TIFF, WebP; read with OCR). Up to 50 MB each.</p>
        <input
          ref={input}
          type="file"
          multiple
          accept={ACCEPT}
          hidden
          onChange={(e) => {
            start([...(e.target.files ?? [])]);
            e.target.value = "";
          }}
        />
      </div>

      {rows.length > 0 && (
        <div className="card upload-list fade-in" aria-live="polite">
          {rows.map((r) => (
            <UploadRow key={r.id} row={r} onDismiss={() => setRows((all) => all.filter((x) => x.id !== r.id))} />
          ))}
        </div>
      )}
    </div>
  );
}

const STATE_TEXT: Record<RowState, string> = {
  hashing: "Preparing…",
  registering: "Preparing…",
  uploading: "Uploading",
  verifying: "Verifying…",
  done: "Uploaded, processing started",
  duplicate: "Already in this knowledge base, skipped",
  error: "Failed",
};

function UploadRow({ row, onDismiss }: { row: Row; onDismiss: () => void }) {
  const pct = Math.round(row.progress * 100);
  const terminal = row.state === "done" || row.state === "duplicate" || row.state === "error";
  return (
    <div className="upload-row">
      <FileIcon name={row.file.name} />
      <div style={{ minWidth: 0 }}>
        <div className="row-between" style={{ gap: 10 }}>
          <span className="ellipsis" style={{ fontWeight: 600 }}>
            {row.file.name}
          </span>
          <span className="faint small" style={{ flex: "none" }}>
            {formatBytes(row.file.size)}
          </span>
        </div>
        {row.state === "error" ? (
          <div className="small" style={{ color: "var(--danger)" }}>
            {row.error ?? "Upload failed"}
          </div>
        ) : row.state === "done" || row.state === "duplicate" ? (
          <div className="small muted">{STATE_TEXT[row.state]}</div>
        ) : (
          <>
            <div className={`progress ${row.state === "uploading" ? "" : "indeterminate"}`} style={{ marginTop: 6 }}>
              <span style={{ width: `${row.state === "uploading" ? pct : 0}%` }} />
            </div>
            <div className="small faint" style={{ marginTop: 3 }}>
              {STATE_TEXT[row.state]}
              {row.state === "uploading" && ` · ${pct}%`}
            </div>
          </>
        )}
      </div>
      <div>
        {row.state === "done" ? (
          <CheckCircle2 size={18} color="var(--success)" />
        ) : row.state === "duplicate" ? (
          <Copy size={16} className="faint" />
        ) : row.state === "error" ? (
          <XCircle size={18} color="var(--danger)" />
        ) : null}
        {terminal && row.state !== "done" && (
          <button className="btn btn-ghost btn-sm btn-icon" onClick={onDismiss} aria-label="Dismiss">
            <X size={14} />
          </button>
        )}
      </div>
    </div>
  );
}
