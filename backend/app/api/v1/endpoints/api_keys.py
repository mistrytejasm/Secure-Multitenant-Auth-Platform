import uuid

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_user_context, require_permission
from app.db.session import get_db
from app.schemas.auth import MessageResponse
from app.schemas.rbac import ApiKeyOut, CreateApiKeyRequest, CreatedApiKey
from app.services import api_key_service
from app.services.audit_service import RequestMeta, record_audit_event

router = APIRouter(prefix="/api-keys", tags=["API Keys"])


@router.get("", response_model=list[ApiKeyOut])
async def list_api_keys(
    ctx: AuthContext = Depends(require_permission("api_keys:create")), db: AsyncSession = Depends(get_db)
):
    return await api_key_service.list_keys(db, ctx.tenant.id)


@router.post("", response_model=CreatedApiKey, status_code=status.HTTP_201_CREATED)
async def create_api_key(
    payload: CreateApiKeyRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("api_keys:create")),
    _user: AuthContext = Depends(get_user_context),  # API keys cannot mint API keys
    db: AsyncSession = Depends(get_db),
):
    key, raw = await api_key_service.create_key(
        db,
        tenant_id=ctx.tenant.id,
        creator_id=ctx.actor_id,
        name=payload.name,
        scopes=payload.scopes,
        expires_in_days=payload.expires_in_days,
        actor_permissions=ctx.permissions,
    )
    await record_audit_event(
        db,
        "api_key.created",
        user_id=ctx.actor_id,
        tenant_id=ctx.tenant.id,
        meta=RequestMeta.from_request(request),
        details={"key_prefix": key.key_prefix, "scopes": key.scopes},
    )
    await db.commit()
    return CreatedApiKey(**api_key_service._serialize(key), api_key=raw)


@router.delete("/{key_id}", response_model=MessageResponse)
async def revoke_api_key(
    key_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("api_keys:revoke")),
    db: AsyncSession = Depends(get_db),
):
    key = await api_key_service.revoke_key(db, ctx.tenant.id, key_id)
    await record_audit_event(
        db,
        "api_key.revoked",
        user_id=ctx.actor_id,
        tenant_id=ctx.tenant.id,
        meta=RequestMeta.from_request(request),
        details={"key_prefix": key.key_prefix},
    )
    await db.commit()
    return MessageResponse(message="API key revoked.")
