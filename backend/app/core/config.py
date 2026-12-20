from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    # ------------------------------------------------------------------ app
    APP_NAME: str = "SaaS Authentication Platform"
    APP_ENV: Literal["development", "test", "production"] = "development"
    DEBUG: bool = False

    # ------------------------------------------------------------- database
    DATABASE_URL: str
    # Non-superuser role the app switches to (SET ROLE) so PostgreSQL RLS applies.
    # Leave empty to disable (e.g. when DATABASE_URL already logs in as that role).
    DB_APP_ROLE: str = "saas_app"
    REDIS_URL: str

    # ------------------------------------------------------------------ jwt
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: Literal["HS256", "HS384", "HS512"] = "HS256"
    JWT_ISSUER: str = "saas-auth-api"
    JWT_AUDIENCE: str = "saas-api"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    # A rotated refresh token re-presented within this window is rejected
    # WITHOUT revoking the family (legitimate concurrent tabs / retries).
    # After the window, reuse is treated as theft and the family is revoked.
    REFRESH_REUSE_GRACE_SECONDS: int = 5
    MFA_CHALLENGE_EXPIRE_SECONDS: int = 300

    EMAIL_VERIFICATION_EXPIRE_MINUTES: int = 30
    PASSWORD_RESET_EXPIRE_MINUTES: int = 15
    INVITATION_EXPIRE_DAYS: int = 7

    # ------------------------------------------------------------- security
    MFA_ENCRYPTION_KEY: str = ""  # Fernet key; derived from JWT secret in dev only
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    TRUSTED_HOSTS: str = "localhost,127.0.0.1,testserver,backend"
    COOKIE_SECURE: bool = False
    COOKIE_DOMAIN: str | None = None
    REFRESH_COOKIE_NAME: str = "refresh_token"
    CSRF_COOKIE_NAME: str = "csrf_token"

    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_LOGIN_PER_ACCOUNT: int = 5  # per account+IP per 15 min
    RATE_LIMIT_LOGIN_PER_IP: int = 100  # per IP per 15 min
    RATE_LIMIT_REGISTER_PER_IP: int = 20  # per hour
    RATE_LIMIT_EMAIL_PER_IP: int = 20  # verify/resend/forgot/reset per 15 min
    RATE_LIMIT_MFA_PER_USER: int = 5  # per 5 min
    RATE_LIMIT_REFRESH_PER_IP: int = 120  # per minute
    RATE_LIMIT_API_KEY_PER_MINUTE: int = 600

    # ---------------------------------------------------------------- email
    EMAIL_BACKEND: Literal["smtp", "console", "memory"] = "smtp"
    SMTP_HOST: str = "localhost"
    SMTP_PORT: int = 1025
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_STARTTLS: bool = False
    SMTP_FROM: str = "noreply@saas-auth.local"
    FRONTEND_URL: str = "http://localhost:5173"

    # ======================================================================
    # RAG platform settings. Every value below can be overridden through the
    # environment; defaults are tuned for a single developer laptop.
    # ======================================================================

    # ------------------------------------------------------------- database
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_POOL_TIMEOUT_SECONDS: float = 10.0

    # ------------------------------------------------------- object storage
    S3_ENDPOINT_URL: str = "http://127.0.0.1:9000"
    # Endpoint the *browser* uses for presigned URLs (may differ inside Docker).
    S3_PUBLIC_ENDPOINT_URL: str = "http://127.0.0.1:9000"
    S3_ACCESS_KEY: str = "minioadmin"
    S3_SECRET_KEY: str = "minioadmin"
    S3_BUCKET: str = "rag-documents"
    S3_REGION: str = "us-east-1"
    PRESIGNED_URL_TTL_SECONDS: int = 900

    # --------------------------------------------------------------- broker
    CELERY_BROKER_URL: str = "amqp://rag:rag@127.0.0.1:5672//"
    RABBITMQ_MANAGEMENT_URL: str = "http://127.0.0.1:15672"
    RABBITMQ_MANAGEMENT_USER: str = "rag"
    RABBITMQ_MANAGEMENT_PASSWORD: str = "rag"
    OUTBOX_POLL_INTERVAL_SECONDS: float = 0.5
    OUTBOX_BATCH_SIZE: int = 100
    # Back-pressure: stop relaying ingestion messages while the embed queue is this deep.
    QUEUE_BACKPRESSURE_MAX_DEPTH: int = 5000
    STAGE_STUCK_AFTER_SECONDS: int = 900  # reconciliation re-queues stages older than this
    TASK_MAX_RETRIES: int = 5
    # Failure testing only (see app/core/faults.py); refused in production.
    FAULT_INJECTION_ENABLED: bool = False
    # Reconciliation sweeps (Postgres <-> Qdrant consistency)
    RECONCILE_ORPHAN_PAGE_SIZE: int = 1000
    RECONCILE_DRIFT_BATCH: int = 100

    # --------------------------------------------------------------- qdrant
    QDRANT_URL: str = "http://127.0.0.1:6333"
    QDRANT_API_KEY: str = ""
    QDRANT_COLLECTION_PREFIX: str = "rag_chunks"
    QDRANT_TIMEOUT_SECONDS: float = 10.0

    # ---------------------------------------------------------------- ollama
    OLLAMA_BASE_URL: str = "http://127.0.0.1:11434"
    OLLAMA_KEEP_ALIVE: str = "10m"

    # ------------------------------------------------------------ embeddings
    # "ollama" is the real provider. "hash" is a deterministic offline embedder
    # that only exists for automated tests and is refused outside APP_ENV=test.
    EMBEDDING_PROVIDER: Literal["ollama", "hash"] = "ollama"
    EMBEDDING_MODEL: str = "qwen3-embedding:0.6b"
    EMBEDDING_DIMENSIONS: int = 1024
    EMBEDDING_BATCH_SIZE: int = 16
    EMBEDDING_MAX_CONCURRENCY: int = 2
    EMBEDDING_TIMEOUT_SECONDS: float = 120.0
    EMBEDDING_MAX_INPUT_TOKENS: int = 8192
    # Qwen3-Embedding is instruction-aware on the *query* side only.
    EMBEDDING_QUERY_INSTRUCTION: str = (
        "Given a user question, retrieve relevant passages from documents that answer the question"
    )

    # ------------------------------------------------------------- reranker
    # Qwen3-Reranker-0.6B (official ggml-org Q8_0 GGUF) served by llama.cpp's
    # `llama-server --reranking` (OpenAI/Jina-style /v1/rerank). Ollama has no
    # rerank API, so the reranker runs as its own small service.
    RERANKER_PROVIDER: Literal["llamacpp", "none"] = "llamacpp"
    RERANKER_URL: str = "http://127.0.0.1:8089"
    RERANKER_MODEL: str = "ggml-org/Qwen3-Reranker-0.6B-Q8_0-GGUF"
    RERANKER_MAX_CONCURRENCY: int = 4
    RERANKER_TIMEOUT_SECONDS: float = 30.0

    # ------------------------------------------------------------------ llm
    LLM_PRIMARY_PROVIDER: Literal["ollama", "groq"] = "ollama"
    LLM_FALLBACK_PROVIDER: Literal["groq", "ollama", "none"] = "groq"
    OLLAMA_CHAT_MODEL: str = "qwen3.5:4b"
    GROQ_API_KEY: str = ""
    GROQ_BASE_URL: str = "https://api.groq.com/openai/v1"
    GROQ_CHAT_MODEL: str = "llama-3.3-70b-versatile"
    LLM_TIMEOUT_SECONDS: float = 120.0
    LLM_CONNECT_TIMEOUT_SECONDS: float = 5.0
    LLM_MAX_OUTPUT_TOKENS: int = 1024
    LLM_TEMPERATURE: float = 0.1
    LLM_MAX_CONCURRENCY: int = 4
    LLM_CIRCUIT_FAILURE_THRESHOLD: int = 3
    LLM_CIRCUIT_RESET_SECONDS: int = 30
    # Optional pricing (USD per 1M tokens) used for cost tracking. 0 = unknown/free.
    GROQ_INPUT_PRICE_PER_MTOK: float = 0.0
    GROQ_OUTPUT_PRICE_PER_MTOK: float = 0.0
    QUERY_REWRITE_ENABLED: bool = True

    # ------------------------------------------------------------ retrieval
    DENSE_TOP_K: int = 40
    SPARSE_TOP_K: int = 40
    RRF_K: int = 60
    # Weight of the BM25 list in RRF (dense list = 1.0). Chosen by evaluation, see eval/reports.
    RRF_SPARSE_WEIGHT: float = 1.0
    RERANK_CANDIDATES: int = 20
    FINAL_TOP_K: int = 6
    CONTEXT_TOKEN_BUDGET: int = 3000
    # Evidence sufficiency: best reranker probability must reach this to answer.
    MIN_EVIDENCE_SCORE: float = 0.30
    # When reranking is disabled the fused score cannot be compared to a probability,
    # so sufficiency falls back to "at least one candidate retrieved".

    # ------------------------------------------------------------- chunking
    CHUNK_STRATEGY: Literal["structure", "recursive", "fixed", "semantic"] = "structure"
    CHUNK_MAX_TOKENS: int = 400
    CHUNK_OVERLAP_TOKENS: int = 60
    TOKENIZER_NAME: str = "Qwen/Qwen3-Embedding-0.6B"
    TOKENIZER_CACHE_DIR: str = str(BACKEND_DIR / ".cache" / "tokenizers")

    # -------------------------------------------------------------- uploads
    MAX_UPLOAD_BYTES: int = 50 * 1024 * 1024
    MAX_BATCH_FILES: int = 2000
    DEFAULT_TENANT_STORAGE_QUOTA_BYTES: int = 5 * 1024 * 1024 * 1024
    DEFAULT_TENANT_MONTHLY_TOKEN_QUOTA: int = 20_000_000
    IDEMPOTENCY_TTL_HOURS: int = 24

    # ------------------------------------------------------------------ ocr
    OCR_PROVIDER: Literal["tesseract", "ollama_vision", "none"] = "tesseract"
    # Tesseract language packs installed in the worker image (multilingual).
    OCR_LANGUAGES: str = "eng+hin+guj+mar+ara+chi_sim+jpn+kor+deu+fra+spa+rus"
    OCR_VISION_MODEL: str = "qwen3.5:4b"
    OCR_MIN_TEXT_CHARS_PER_PAGE: int = 20
    OCR_DPI: int = 200

    # ---------------------------------------------------------- rate limits
    # Token bucket: capacity (burst) + refill per second.
    RL_API_USER_CAPACITY: int = 120
    RL_API_USER_REFILL_PER_SEC: float = 2.0
    RL_API_IP_CAPACITY: int = 300
    RL_API_IP_REFILL_PER_SEC: float = 5.0
    RL_QUERY_USER_PER_MINUTE: int = 30
    RL_QUERY_TENANT_PER_MINUTE: int = 300
    RL_UPLOAD_USER_PER_MINUTE: int = 2500
    RL_BATCH_TENANT_PER_HOUR: int = 200
    RL_LLM_CONCURRENT_PER_TENANT: int = 8
    RL_LLM_CONCURRENT_PER_USER: int = 3

    # ------------------------------------------------------------ telemetry
    OTEL_ENABLED: bool = False
    OTEL_EXPORTER_OTLP_ENDPOINT: str = "http://127.0.0.1:4317"
    OTEL_SERVICE_NAME: str = "rag-api"
    OTEL_DEPLOYMENT_ENVIRONMENT: str = "development"
    LOG_FORMAT: Literal["json", "text"] = "json"
    LOG_LEVEL: str = "INFO"
    # Raw document text / prompts are never logged unless explicitly enabled.
    LOG_SENSITIVE_CONTENT: bool = False

    model_config = SettingsConfigDict(
        env_file=(PROJECT_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    @model_validator(mode="after")
    def _validate_production(self) -> "Settings":
        if self.APP_ENV == "production":
            if len(self.JWT_SECRET_KEY) < 32:
                raise ValueError("JWT_SECRET_KEY must be at least 32 characters in production.")
            if not self.MFA_ENCRYPTION_KEY:
                raise ValueError("MFA_ENCRYPTION_KEY is required in production.")
            if not self.COOKIE_SECURE:
                raise ValueError("COOKIE_SECURE must be true in production.")
            if "*" in self.CORS_ORIGINS:
                raise ValueError("Wildcard CORS origins are not allowed.")
            if self.S3_ACCESS_KEY == "minioadmin":
                raise ValueError("Default MinIO credentials are not allowed in production.")
            if self.FAULT_INJECTION_ENABLED:
                raise ValueError("FAULT_INJECTION_ENABLED must never be set in production.")
        if self.EMBEDDING_PROVIDER == "hash" and self.APP_ENV != "test":
            raise ValueError("EMBEDDING_PROVIDER=hash is a test-only embedder.")
        if self.CHUNK_OVERLAP_TOKENS >= self.CHUNK_MAX_TOKENS:
            raise ValueError("CHUNK_OVERLAP_TOKENS must be smaller than CHUNK_MAX_TOKENS.")
        return self

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def trusted_hosts_list(self) -> list[str]:
        return [h.strip() for h in self.TRUSTED_HOSTS.split(",") if h.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
