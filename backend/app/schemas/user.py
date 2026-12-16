import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.auth import StrictModel


class TenantMembershipSummary(BaseModel):
    tenant_id: uuid.UUID
    name: str
    slug: str
    role: str


class CurrentTenant(BaseModel):
    id: uuid.UUID
    name: str
    slug: str


class MeResponse(BaseModel):
    id: uuid.UUID
    name: str
    email: str
    mfa_enabled: bool
    created_at: datetime
    tenant: CurrentTenant
    membership_id: uuid.UUID
    role: str
    permissions: list[str]
    tenants: list[TenantMembershipSummary]


class UpdateProfileRequest(StrictModel):
    name: str = Field(min_length=2, max_length=100)


class SessionOut(BaseModel):
    id: uuid.UUID
    tenant_name: str
    user_agent: str | None
    ip_address: str | None
    last_active_at: datetime
    expires_at: datetime
    current: bool


class MfaSetupResponse(BaseModel):
    secret: str
    provisioning_uri: str
    qr_code: str  # data:image/svg+xml;base64,...


class MfaCodeRequest(StrictModel):
    code: str = Field(min_length=6, max_length=8)


class MfaRecoveryCodesResponse(BaseModel):
    message: str
    recovery_codes: list[str]


class MfaDisableRequest(StrictModel):
    password: str = Field(min_length=1, max_length=128)
    code: str | None = Field(default=None, min_length=6, max_length=8)
    recovery_code: str | None = Field(default=None, min_length=8, max_length=32)


class MfaRegenerateRequest(StrictModel):
    password: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=6, max_length=8)


class MfaStatus(BaseModel):
    enabled: bool
    recovery_codes_remaining: int
