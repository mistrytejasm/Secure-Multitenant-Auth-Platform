from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, require_permission
from app.db.session import get_db
from app.models.security_models import AuditLog
from app.models.user import User
from app.schemas.rbac import AuditLogPage, TenantOut, UpdateTenantRequest
from app.services.audit_service import RequestMeta, record_audit_event

router = APIRouter(tags=["Organization"])


@router.get("/tenants/current", response_model=TenantOut)
async def get_tenant(ctx: AuthContext = Depends(require_permission("settings:read"))):
    return ctx.tenant


@router.patch("/tenants/current", response_model=TenantOut)
async def update_tenant(
    payload: UpdateTenantRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("settings:update")),
    db: AsyncSession = Depends(get_db),
):
    tenant = ctx.tenant
    tenant.name = payload.name.strip()
    await record_audit_event(
        db,
        "tenant.updated",
        user_id=ctx.actor_id,
        tenant_id=tenant.id,
        meta=RequestMeta.from_request(request),
        details={"name": tenant.name},
    )
    await db.commit()
    return tenant


@router.get("/audit-logs", response_model=AuditLogPage)
async def list_audit_logs(
    ctx: AuthContext = Depends(require_permission("audit_logs:read")),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    event_type: str | None = Query(None, max_length=100),
):
    conditions = [AuditLog.tenant_id == ctx.tenant.id]
    if event_type:
        conditions.append(AuditLog.event_type.startswith(event_type, autoescape=True))
    total = (await db.execute(select(func.count()).select_from(AuditLog).where(*conditions))).scalar_one()
    rows = await db.execute(
        select(AuditLog, User.email)
        .outerjoin(User, User.id == AuditLog.user_id)
        .where(*conditions)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    items = [
        {
            "id": a.id,
            "event_type": a.event_type,
            "user_id": a.user_id,
            "user_email": email,
            "ip_address": a.ip_address,
            "details": a.details,
            "created_at": a.created_at,
        }
        for a, email in rows.all()
    ]
    return AuditLogPage(items=items, total=total, limit=limit, offset=offset)
