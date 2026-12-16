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
