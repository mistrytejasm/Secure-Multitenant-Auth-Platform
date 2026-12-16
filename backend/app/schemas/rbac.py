import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field

from app.schemas.auth import StrictModel


class PermissionOut(BaseModel):
    id: uuid.UUID
    code: str
    description: str | None


class RoleOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    is_system: bool
    permissions: list[str]
    member_count: int = 0


class CreateRoleRequest(StrictModel):
    name: str = Field(min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    permission_codes: list[str] = Field(default_factory=list, max_length=100)


class UpdateRoleRequest(StrictModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    permission_codes: list[str] | None = Field(default=None, max_length=100)


class MemberOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    email: str
    role_id: uuid.UUID
    role_name: str
    status: str
    joined_at: datetime


class UpdateMembershipRequest(StrictModel):
    role_id: uuid.UUID | None = None
    status: Literal["active", "suspended"] | None = None


class InviteMemberRequest(StrictModel):
    email: EmailStr
    role_id: uuid.UUID


class InvitationOut(BaseModel):
    id: uuid.UUID
    email: str
    role_id: uuid.UUID
    role_name: str
    expires_at: datetime
    expired: bool
    created_at: datetime


class AcceptInviteRequest(StrictModel):
    token: str = Field(min_length=20, max_length=200)


class AcceptInviteResponse(BaseModel):
    message: str
    tenant_slug: str
    tenant_name: str


class AuditLogOut(BaseModel):
    id: uuid.UUID
    event_type: str
    user_id: uuid.UUID | None
    user_email: str | None = None
    ip_address: str | None
    details: dict
    created_at: datetime


class AuditLogPage(BaseModel):
    items: list[AuditLogOut]
    total: int
    limit: int
    offset: int


class ApiKeyOut(BaseModel):
    id: uuid.UUID
    name: str
    key_prefix: str
    scopes: list[str]
    is_active: bool
    expires_at: datetime | None
    last_used_at: datetime | None
    created_at: datetime


class CreateApiKeyRequest(StrictModel):
    name: str = Field(min_length=2, max_length=100)
    scopes: list[str] = Field(default_factory=list, max_length=50)
    expires_in_days: int | None = Field(default=90, ge=1, le=365)


class CreatedApiKey(ApiKeyOut):
    api_key: str  # shown exactly once


class TenantOut(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    is_active: bool
    created_at: datetime


class UpdateTenantRequest(StrictModel):
    name: str = Field(min_length=2, max_length=150)
