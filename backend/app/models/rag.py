"""Relational schema for the RAG platform.

PostgreSQL is the **source of truth** for ownership, permissions, lifecycle
state and chunk text. Object storage holds the original bytes and large
artifacts (extracted blocks, embeddings checkpoint). Qdrant holds only vectors
plus the metadata needed to filter them - it can always be rebuilt from here.

Every table carries ``tenant_id`` and has a PostgreSQL row-level-security
policy (migration ``c1a2b3d4e5f6``), so even a query that forgets the tenant
predicate cannot read another tenant's rows.

Composite foreign keys ``(x_id, tenant_id) -> parent(id, tenant_id)`` make it
impossible to attach a row to a parent that belongs to another tenant.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


def _uuid_col(*args, **kw) -> Mapped:
    return mapped_column(Uuid(as_uuid=True), *args, **kw)


# --------------------------------------------------------------------------- KB
class KnowledgeBase(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A named collection of documents; the unit of access control for retrieval.

    ``visibility``:
      * ``tenant``     - every member with ``knowledge_bases:read`` can search it.
      * ``restricted`` - only explicit KB members (and holders of
        ``knowledge_bases:manage``) can search it.
    """

    __tablename__ = "knowledge_bases"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_kb_id_tenant"),
        Index(
            "uq_kb_tenant_name_active",
            "tenant_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = _uuid_col(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    visibility: Mapped[str] = mapped_column(String(20), nullable=False, default="tenant")
    # Chunking configuration is per KB so different corpora can use different strategies.
    chunk_strategy: Mapped[str] = mapped_column(String(20), nullable=False, default="structure")
    chunk_max_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=400)
    chunk_overlap_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    embedding_model: Mapped[str] = mapped_column(String(200), nullable=False)
    created_by_user_id: Mapped[uuid.UUID | None] = _uuid_col(ForeignKey("users.id", ondelete="SET NULL"))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class KnowledgeBaseMember(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Explicit grant of a restricted KB to a user (``viewer`` or ``editor``)."""

    __tablename__ = "knowledge_base_members"
    __table_args__ = (
        UniqueConstraint("knowledge_base_id", "user_id", name="uq_kb_member"),
        ForeignKeyConstraint(
            ["knowledge_base_id", "tenant_id"],
            ["knowledge_bases.id", "knowledge_bases.tenant_id"],
            ondelete="CASCADE",
            name="fk_kb_member_kb_tenant",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = _uuid_col(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    knowledge_base_id: Mapped[uuid.UUID] = _uuid_col(nullable=False, index=True)
    user_id: Mapped[uuid.UUID] = _uuid_col(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    access: Mapped[str] = mapped_column(String(20), nullable=False, default="viewer")


# --------------------------------------------------------------------- batches
class IngestionBatch(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A group of documents registered together (up to ``MAX_BATCH_FILES``).

    Progress counts are *derived* from document statuses at read time, never
    stored, so concurrent workers can't corrupt them with lost updates.
    """

    __tablename__ = "ingestion_batches"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_batch_id_tenant"),
        ForeignKeyConstraint(
            ["knowledge_base_id", "tenant_id"],
            ["knowledge_bases.id", "knowledge_bases.tenant_id"],
            ondelete="CASCADE",
            name="fk_batch_kb_tenant",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = _uuid_col(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    knowledge_base_id: Mapped[uuid.UUID] = _uuid_col(nullable=False, index=True)
    created_by_user_id: Mapped[uuid.UUID | None] = _uuid_col(ForeignKey("users.id", ondelete="SET NULL"))
    total_documents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ------------------------------------------------------------------- documents
class Document(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One uploaded file and its processing lifecycle.

    Status machine (see ``app.ingestion.states``)::

        PENDING_UPLOAD -> QUEUED -> VALIDATING -> EXTRACTING -> CHUNKING
            -> EMBEDDING -> INDEXING -> COMPLETED
        any stage -> FAILED ;  any -> DELETING -> DELETED
    """

    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_document_id_tenant"),
        ForeignKeyConstraint(
            ["knowledge_base_id", "tenant_id"],
            ["knowledge_bases.id", "knowledge_bases.tenant_id"],
            ondelete="CASCADE",
            name="fk_document_kb_tenant",
        ),
        ForeignKeyConstraint(
            ["batch_id", "tenant_id"],
            ["ingestion_batches.id", "ingestion_batches.tenant_id"],
            ondelete="SET NULL (batch_id)",
            name="fk_document_batch_tenant",
        ),
        # Duplicate detection: the same bytes can exist once per KB (ignoring deleted docs).
        Index(
            "uq_document_kb_sha256_active",
            "knowledge_base_id",
            "sha256",
            unique=True,
            postgresql_where=text("deleted_at IS NULL AND sha256 IS NOT NULL"),
        ),
        Index("ix_documents_status_updated", "status", "updated_at"),
        Index("ix_documents_tenant_kb_created", "tenant_id", "knowledge_base_id", "created_at"),
    )

    tenant_id: Mapped[uuid.UUID] = _uuid_col(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    knowledge_base_id: Mapped[uuid.UUID] = _uuid_col(nullable=False)
    batch_id: Mapped[uuid.UUID | None] = _uuid_col(nullable=True, index=True)
    uploaded_by_user_id: Mapped[uuid.UUID | None] = _uuid_col(ForeignKey("users.id", ondelete="SET NULL"))
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(20), nullable=False)  # pdf, docx, txt, md, html, png, jpg
    content_type: Mapped[str] = mapped_column(String(120), nullable=False)
    declared_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # verified after upload
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING_UPLOAD")
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Version currently served to search (NULL until the first successful index).
    # Differs from current_version while a re-index is in progress, so the old
    # version keeps answering questions until the new one is complete.
    indexed_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    languages: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # {"en": 0.8, "hi": 0.2}
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ocr_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    coverage_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DocumentVersion(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """What a given processing version of a document was built with.

    A new version is created when a document is re-processed (e.g. after an
    embedding-model or chunking change). Chunk IDs include the version, so old
    and new chunks never collide; retrieval only accepts chunks of
    ``documents.current_version``.
    """

    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint("document_id", "version", name="uq_document_version"),
        ForeignKeyConstraint(
            ["document_id", "tenant_id"],
            ["documents.id", "documents.tenant_id"],
            ondelete="CASCADE",
            name="fk_docversion_document_tenant",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = _uuid_col(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    document_id: Mapped[uuid.UUID] = _uuid_col(nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(200), nullable=False)
    embedding_dimensions: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_strategy: Mapped[str] = mapped_column(String(20), nullable=False)
    chunk_max_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_overlap_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    extraction_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    embeddings_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PROCESSING")
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)


class DocumentChunk(Base, TimestampMixin):
    """One retrievable chunk. ``id`` is deterministic (see ``chunk_id``), which
    is what makes reprocessing idempotent: the same input produces the same IDs,
    and ``INSERT ... ON CONFLICT DO UPDATE`` overwrites instead of duplicating.
    """

    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "version", "ordinal", name="uq_chunk_doc_version_ordinal"),
        ForeignKeyConstraint(
            ["document_id", "tenant_id"],
            ["documents.id", "documents.tenant_id"],
            ondelete="CASCADE",
            name="fk_chunk_document_tenant",
        ),
        Index("ix_chunks_tenant_kb", "tenant_id", "knowledge_base_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_col(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = _uuid_col(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    knowledge_base_id: Mapped[uuid.UUID] = _uuid_col(nullable=False)
    document_id: Mapped[uuid.UUID] = _uuid_col(nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # Text actually embedded = section path header + content (contextual header).
    embed_text_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    block_types: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    parent_id: Mapped[uuid.UUID | None] = _uuid_col(nullable=True)  # section-level parent for parent-child
    chunk_strategy: Mapped[str] = mapped_column(String(20), nullable=False)
    embedding_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class IngestionJob(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Per-(document, version, stage) execution record for observability.

    Upserted by workers; ``attempts`` counts deliveries, so duplicate delivery
    is visible rather than silent.
    """

    __tablename__ = "ingestion_jobs"
    __table_args__ = (
        UniqueConstraint("document_id", "version", "stage", name="uq_job_doc_version_stage"),
        ForeignKeyConstraint(
            ["document_id", "tenant_id"],
            ["documents.id", "documents.tenant_id"],
            ondelete="CASCADE",
            name="fk_job_document_tenant",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = _uuid_col(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    document_id: Mapped[uuid.UUID] = _uuid_col(nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    stage: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


# ---------------------------------------------------------------------- outbox
class OutboxEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Message waiting to be published to RabbitMQ (transactional outbox).

    Written in the **same transaction** as the state change it announces, then
    published by ``app.workers.outbox_relay``. If the process dies after commit
    but before publishing, the relay simply publishes it later.
    """

    __tablename__ = "outbox_events"
    __table_args__ = (
        Index("ix_outbox_pending", "available_at", postgresql_where=text("status = 'pending'")),
    )

    tenant_id: Mapped[uuid.UUID | None] = _uuid_col(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True
    )
    task_name: Mapped[str] = mapped_column(String(120), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    # Same key -> same Celery task id -> broker-level duplicate is detectable.
    dedup_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


# --------------------------------------------------------------- conversations
class Conversation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A chat thread owned by one user inside one tenant."""

    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_conversation_id_tenant"),
        Index("ix_conversations_user_updated", "tenant_id", "user_id", "updated_at"),
    )

    tenant_id: Mapped[uuid.UUID] = _uuid_col(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[uuid.UUID] = _uuid_col(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    knowledge_base_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Message(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A user or assistant message.

    ``status``: ``complete``, ``interrupted`` (client disconnected mid-stream;
    the partial text is kept and flagged) or ``failed`` (provider error).
    """

    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_message_id_tenant"),
        ForeignKeyConstraint(
            ["conversation_id", "tenant_id"],
            ["conversations.id", "conversations.tenant_id"],
            ondelete="CASCADE",
            name="fk_message_conversation_tenant",
        ),
        Index("ix_messages_conversation_created", "conversation_id", "created_at"),
    )

    tenant_id: Mapped[uuid.UUID] = _uuid_col(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    conversation_id: Mapped[uuid.UUID] = _uuid_col(nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="complete")
    grounding_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    rewritten_query: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider: Mapped[str | None] = mapped_column(String(40), nullable=True)
    model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retrieval_trace: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class Citation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A validated source reference attached to an assistant message."""

    __tablename__ = "citations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["message_id", "tenant_id"],
            ["messages.id", "messages.tenant_id"],
            ondelete="CASCADE",
            name="fk_citation_message_tenant",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = _uuid_col(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    message_id: Mapped[uuid.UUID] = _uuid_col(nullable=False, index=True)
    marker: Mapped[int] = mapped_column(Integer, nullable=False)  # the [n] used in the answer
    chunk_id: Mapped[uuid.UUID] = _uuid_col(nullable=False)
    document_id: Mapped[uuid.UUID] = _uuid_col(nullable=False)
    document_name: Mapped[str] = mapped_column(String(255), nullable=False)
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)


# ----------------------------------------------------------------------- usage
class UsageRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One model call's token usage, attributable to a document or a query.

    ``operation`` values: ``embed_document``, ``embed_query``, ``rerank``,
    ``llm_rewrite``, ``llm_answer``, ``ocr_vision``.
    """

    __tablename__ = "usage_records"
    __table_args__ = (
        Index("ix_usage_tenant_created", "tenant_id", "created_at"),
        Index("ix_usage_document", "document_id"),
        Index("ix_usage_query", "query_id"),
    )

    tenant_id: Mapped[uuid.UUID] = _uuid_col(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[uuid.UUID | None] = _uuid_col(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    operation: Mapped[str] = mapped_column(String(40), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[float] = mapped_column(Numeric(12, 6), nullable=False, default=0)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    document_id: Mapped[uuid.UUID | None] = _uuid_col(nullable=True)
    knowledge_base_id: Mapped[uuid.UUID | None] = _uuid_col(nullable=True)
    conversation_id: Mapped[uuid.UUID | None] = _uuid_col(nullable=True)
    message_id: Mapped[uuid.UUID | None] = _uuid_col(nullable=True)
    # One user question/search = one query_id; groups embed+rerank+rewrite+answer.
    query_id: Mapped[uuid.UUID | None] = _uuid_col(nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class TenantUsageCounter(Base):
    """Atomic quota counter. ``period`` is ``YYYY-MM`` for monthly metrics and
    ``lifetime`` for storage. Reservation is a single conditional UPDATE::

        UPDATE ... SET used = used + :n WHERE used + :n <= limit_value
    """

    __tablename__ = "tenant_usage_counters"

    tenant_id: Mapped[uuid.UUID] = _uuid_col(ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    metric: Mapped[str] = mapped_column(String(40), primary_key=True)
    period: Mapped[str] = mapped_column(String(10), primary_key=True)
    used: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    limit_value: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class IdempotencyRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Stored response for an ``Idempotency-Key`` so retries replay, not repeat."""

    __tablename__ = "idempotency_records"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "key", name="uq_idempotency_key"),)

    tenant_id: Mapped[uuid.UUID] = _uuid_col(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[uuid.UUID] = _uuid_col(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    key: Mapped[str] = mapped_column(String(100), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_body: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
