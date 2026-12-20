"""Request/response models for knowledge bases, documents, search and chat.

Note what is *absent*: no request model accepts a ``tenant_id``. The tenant
always comes from the authenticated session (see ``app.api.deps``).
"""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Strategy = Literal["structure", "recursive", "fixed"]


class KnowledgeBaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    visibility: Literal["tenant", "restricted"] = "tenant"
    chunk_strategy: Strategy | None = None
    chunk_max_tokens: int | None = Field(default=None, ge=64, le=2048)
    chunk_overlap_tokens: int | None = Field(default=None, ge=0, le=512)


class KnowledgeBaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    description: str | None
    visibility: str
    chunk_strategy: str
    chunk_max_tokens: int
    chunk_overlap_tokens: int
    embedding_model: str
    created_at: datetime
    document_count: int = 0
    completed_count: int = 0
    total_bytes: int = 0


class KnowledgeBaseMemberIn(BaseModel):
    user_id: uuid.UUID
    access: Literal["viewer", "editor"] = "viewer"


class FileIn(BaseModel):
    client_ref: str = Field(
        default="", max_length=200, description="Opaque id echoed back (e.g. the browser's file index)."
    )
    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(gt=0)
    content_type: str = Field(min_length=1, max_length=150)
    sha256: str | None = Field(default=None, min_length=64, max_length=64)

    @field_validator("filename")
    @classmethod
    def _no_paths(cls, v: str) -> str:
        if "/" in v or "\\" in v or v in (".", "..") or "\x00" in v:
            raise ValueError("filename must not contain path separators")
        return v


class BatchCreate(BaseModel):
    files: list[FileIn] = Field(min_length=1)


class BatchComplete(BaseModel):
    document_ids: list[uuid.UUID] | None = Field(
        default=None, description="Subset to complete; default all in the batch."
    )


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    knowledge_base_id: uuid.UUID
    batch_id: uuid.UUID | None
    filename: str
    file_type: str
    content_type: str
    size_bytes: int | None
    declared_size_bytes: int
    status: str
    current_version: int
    indexed_version: int | None
    language: str | None
    languages: dict | None
    page_count: int | None
    ocr_pages: int | None
    chunk_count: int | None
    coverage_ratio: float | None
    embedding_model: str | None
    error_code: str | None
    error_message: str | None
    attempts: int
    created_at: datetime
    queued_at: datetime | None
    completed_at: datetime | None


class DocumentList(BaseModel):
    items: list[DocumentOut]
    total: int
    limit: int
    offset: int


class ReprocessIn(BaseModel):
    reason: str = Field(default="manual", max_length=200)


class SearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    knowledge_base_ids: list[uuid.UUID] | None = None
    document_ids: list[uuid.UUID] | None = Field(default=None, max_length=100)
    languages: list[str] | None = Field(default=None, max_length=20)
    mode: Literal["dense", "sparse", "hybrid"] = "hybrid"
    rerank: bool = True
    top_k: int = Field(default=6, ge=1, le=50)
    sparse_weight: float | None = Field(
        default=None, ge=0, le=2, description="RRF weight of the BM25 list in hybrid mode (dense = 1.0)."
    )
    rerank_candidates: int | None = Field(
        default=None, ge=1, le=50, description="How many fused candidates the reranker scores (default from settings)."
    )


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: uuid.UUID | None = None
    knowledge_base_ids: list[uuid.UUID] | None = None
    document_ids: list[uuid.UUID] | None = Field(default=None, max_length=100)
    mode: Literal["dense", "sparse", "hybrid"] = "hybrid"
    rerank: bool = True


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    title: str
    knowledge_base_ids: list
    created_at: datetime
    updated_at: datetime


class QuotaSetIn(BaseModel):
    metric: Literal["storage_bytes", "tokens"]
    limit: int = Field(ge=0)
