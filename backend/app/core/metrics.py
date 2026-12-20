"""Application metrics (OpenTelemetry instruments).

All instruments are created from the global meter. When telemetry is disabled
they are no-ops, so modules can record metrics unconditionally.

Naming follows OTel conventions: dot-separated, unit in the ``unit`` field.
Attribute values must be low-cardinality (stage names, providers, status) -
never document IDs or user IDs, which would explode the metric series count.
Per-tenant usage is answered from the ``usage_records`` table instead.
"""

from opentelemetry import metrics, trace

meter = metrics.get_meter("rag.platform")
tracer = trace.get_tracer("rag.platform")

# --- HTTP / API --------------------------------------------------------------
rate_limit_rejections = meter.create_counter(
    "rag.rate_limit.rejections", description="Requests rejected by a rate/concurrency limit"
)
quota_rejections = meter.create_counter("rag.quota.rejections", description="Requests rejected by a quota")

# --- Ingestion -----------------------------------------------------------------
documents_registered = meter.create_counter("rag.documents.registered", description="Documents registered")
stage_duration = meter.create_histogram(
    "rag.ingestion.stage.duration", unit="ms", description="Duration of one pipeline stage for one document"
)
stage_failures = meter.create_counter("rag.ingestion.stage.failures", description="Failed stage attempts")
documents_completed = meter.create_counter(
    "rag.documents.completed", description="Documents that reached a terminal state"
)
document_processing_time = meter.create_histogram(
    "rag.documents.processing_time", unit="ms", description="Upload-complete to indexed"
)
queue_wait_time = meter.create_histogram(
    "rag.queue.wait_time", unit="ms", description="Time from outbox insert to task start"
)
outbox_published = meter.create_counter("rag.outbox.published", description="Outbox events published")
chunks_created = meter.create_counter("rag.chunks.created", description="Chunks produced")

# --- Models --------------------------------------------------------------------
embedding_latency = meter.create_histogram("rag.embedding.latency", unit="ms", description="Embedding call")
embedding_texts = meter.create_counter("rag.embedding.texts", description="Texts embedded")
tokens_used = meter.create_counter(
    "rag.tokens", unit="{token}", description="Tokens consumed (attributes: operation, provider, direction)"
)
llm_latency = meter.create_histogram("rag.llm.latency", unit="ms", description="LLM call latency")
llm_ttft = meter.create_histogram("rag.llm.time_to_first_token", unit="ms", description="Streaming TTFT")
llm_fallbacks = meter.create_counter("rag.llm.fallbacks", description="Requests served by the fallback LLM")
provider_errors = meter.create_counter("rag.provider.errors", description="Provider call errors")

# --- Retrieval -----------------------------------------------------------------
retrieval_stage_latency = meter.create_histogram(
    "rag.retrieval.stage.latency", unit="ms", description="Latency of each retrieval stage"
)
vector_index_latency = meter.create_histogram(
    "rag.vector.index.latency", unit="ms", description="Qdrant upsert latency"
)
abstentions = meter.create_counter("rag.answers.abstained", description="Answers that abstained")
answers = meter.create_counter("rag.answers", description="Answers produced (attribute: grounding_status)")
