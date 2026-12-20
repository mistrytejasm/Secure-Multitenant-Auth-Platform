# Implementation Plan

This plan records the design decisions made **before** writing code. The learning guide
(`COMPLETE_END_TO_END_PROJECT_GUIDE.md`) and `END_TO_END_ARCHITECTURE.md` explain the
final implementation; this file is the record of intent.

## Key decisions

| Area | Decision | Why |
|---|---|---|
| Identity | Reuse `AuthContext`/`require_permission`; add RAG permission codes | Auth is already tested; don't rebuild it |
| Tenant isolation | 3 layers: RLS on every new tenant table, explicit `tenant_id` predicates in queries, mandatory Qdrant payload filter built server-side | Defence in depth; one bug shouldn't leak data |
| KB permissions | A knowledge base is `tenant` (all members with `knowledge_bases:read`) or `restricted` (explicit KB members + KB managers). Allowed KB IDs are computed in PostgreSQL and pushed into the vector filter | Simple, auditable, filter is enforced *inside* the search |
| Object storage | S3 API (MinIO locally), presigned PUT for direct browser upload, server verifies size + magic bytes + SHA-256 after upload | API never streams large files |
| Broker | RabbitMQ + Celery, one queue per stage, `acks_late`, `reject_on_worker_lost`, DLX per queue | Durable, at-least-once, independently scalable |
| Publication | **Transactional outbox** for every pipeline message (API and stage-to-stage) + relay process using `FOR UPDATE SKIP LOCKED` | A crash between DB commit and publish can't lose work |
| Idempotency | Deterministic chunk IDs `uuid5(doc_id, version, ordinal, content_hash)`; `ON CONFLICT` upserts; conditional status transitions (`UPDATE … WHERE status = expected`); Qdrant upsert by ID | At-least-once delivery is safe |
| Extraction | Structure-preserving **block model** (heading / paragraph / list / table / code / caption with page + section path). PDF via PyMuPDF (`get_text("dict")` + `find_tables`), DOCX via python-docx walking the body in order, HTML via BeautifulSoup walker, TXT with charset detection, Markdown parsed by line grammar | Tables, headings, pages survive; nothing flattened |
| Multilingual | Unicode NFC normalisation (not NFKC — keeps meaning), charset detection, per-document and per-chunk language detection, script-aware BM25 tokenizer (CJK/Thai → character bigrams), multilingual OCR languages, multilingual embedding model, answer in the question's language | Works for Hindi, Arabic, Chinese, etc. without English-only assumptions |
| No information loss | Extraction stores the full block JSON in object storage; chunker carries every block; a **coverage check** verifies every block's text appears in at least one chunk and records `coverage_ratio` | Measurable, not just promised |
| OCR | Provider interface: `tesseract` (multilingual packs in the worker image) and `ollama_vision` (local VLM); pages with no text layer are routed to OCR | Scanned PDFs and images |
| Chunking | Default **structure-aware + token-aware** using the actual Qwen3 tokenizer; also fixed, recursive, and semantic strategies selectable per KB | Strategy is configuration, not hard-coded |
| Embeddings | `qwen3-embedding:0.6b` via Ollama `/api/embed` in batches; query side uses the Qwen3 instruction prefix; model+dimension recorded per chunk; dimension validated | Multilingual, local, versioned |
| Sparse | Own BM25 encoder → Qdrant sparse vectors with server-side IDF modifier | Language-agnostic and tenant-filtered in the same collection |
| Vector store | One Qdrant collection per embedding model version, payload partitioned by `tenant_id` (`is_tenant` index) | Scales to many tenants without thousands of collections |
| Fusion | Client-side Reciprocal Rank Fusion (k=60) | Measurable per-stage, provider independent |
| Reranker | `Qwen/Qwen3-Reranker-0.6B` in a separate `ml-service` (FastAPI + transformers, CPU) | One model copy shared by all API replicas |
| LLM | Router: Ollama (`qwen3.5:4b`) first, Groq fallback on connect error / timeout / 5xx / 429 / open circuit; streaming falls back only before the first token | Local-first, resilient |
| Tokens | Every provider call returns `TokenUsage`; stored in `usage_records` linked to tenant, user, document, conversation/message, operation | "How many tokens did this document/search cost" is a SQL query |
| Rate limiting | Atomic Lua scripts: token bucket (request rate), sliding-window counter (per-tenant), concurrency semaphore (expensive ops), quota reserve/commit (tokens, storage) | Shared across instances, race-free |
| Observability | OpenTelemetry SDK (traces, metrics, logs) in API, workers, relay, ml-service → OTLP → SigNoz; JSON logs with `trace_id` | Vendor-neutral, one pipeline |
| Streaming | SSE (`text/event-stream`), disconnect polling cancels the provider request, partial answers saved with status `interrupted` | Correct cleanup |

## Phase order

1. Foundation (config, JSON logging, errors, telemetry, health/ready, `/me`)
2. Rate limiting, quotas
3. Upload + storage
4. Background processing (outbox, Celery, DLQ, reconciliation)
5. Extraction, chunking, embeddings
6. Qdrant + hybrid retrieval + rerank
7. RAG QA + citations + grounding
8. Streaming
9. Evaluation
10. Monitoring, load tests, failure tests
11. Frontend, E2E
12. Documentation
