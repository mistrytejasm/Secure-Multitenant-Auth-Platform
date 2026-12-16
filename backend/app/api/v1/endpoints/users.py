from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_user_context
from app.db.session import get_db
from app.schemas.user import MeResponse, UpdateProfileRequest
from app.services import auth_service
from app.services.audit_service import RequestMeta, record_audit_event

router = APIRouter(prefix="/users", tags=["Users"])


async def _me(ctx: AuthContext, db: AsyncSession) -> MeResponse:
    user = ctx.user
    # Listing the caller's own organizations is a read across tenants.
    tenants = await auth_service.list_user_tenants(db, user.id)
    return MeResponse(
        id=user.id,
        name=user.name,
        email=user.email,
        mfa_enabled=user.mfa_enabled,
        created_at=user.created_at,
        tenant={"id": ctx.tenant.id, "name": ctx.tenant.name, "slug": ctx.tenant.slug},
        membership_id=ctx.membership.id,
        role=ctx.role.name,
        permissions=sorted(ctx.permissions),
        tenants=tenants,
    )


@router.get("/me", response_model=MeResponse)
async def get_me(ctx: AuthContext = Depends(get_user_context), db: AsyncSession = Depends(get_db)):
    """Current user, active organization, role and *effective* permissions (from the DB)."""
    return await _me(ctx, db)


@router.patch("/me", response_model=MeResponse)
async def update_me(
    payload: UpdateProfileRequest,
    request: Request,
    ctx: AuthContext = Depends(get_user_context),
    db: AsyncSession = Depends(get_db),
):
    ctx.user.name = payload.name.strip()
    await record_audit_event(
        db,
        "user.profile_updated",
        user_id=ctx.user.id,
        tenant_id=ctx.tenant.id,
        meta=RequestMeta.from_request(request),
    )
    await db.commit()
    return await _me(ctx, db)
