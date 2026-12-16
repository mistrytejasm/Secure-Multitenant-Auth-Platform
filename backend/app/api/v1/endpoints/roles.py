import uuid

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, require_permission
from app.db.session import get_db
from app.schemas.auth import MessageResponse
from app.schemas.rbac import CreateRoleRequest, PermissionOut, RoleOut, UpdateRoleRequest
from app.services import rbac_service
from app.services.audit_service import RequestMeta, record_audit_event

router = APIRouter(tags=["Roles & Permissions"])


@router.get("/permissions", response_model=list[PermissionOut])
async def list_permissions(
    _: AuthContext = Depends(require_permission("roles:read")), db: AsyncSession = Depends(get_db)
):
    catalog = await rbac_service.ensure_permissions_seeded(db)
    return sorted(
        (PermissionOut(id=p.id, code=p.code, description=p.description) for p in catalog.values()),
        key=lambda p: p.code,
    )


@router.get("/roles", response_model=list[RoleOut])
async def list_roles(
    ctx: AuthContext = Depends(require_permission("roles:read")), db: AsyncSession = Depends(get_db)
):
    return await rbac_service.list_roles(db, ctx.tenant.id)


@router.post("/roles", response_model=RoleOut, status_code=status.HTTP_201_CREATED)
async def create_role(
    payload: CreateRoleRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("roles:create")),
    db: AsyncSession = Depends(get_db),
):
    role = await rbac_service.create_role(
        db, ctx.tenant.id, payload.name, payload.description, set(payload.permission_codes), ctx.permissions
    )
    await record_audit_event(
        db,
        "role.created",
        user_id=ctx.actor_id,
        tenant_id=ctx.tenant.id,
        meta=RequestMeta.from_request(request),
        details={"role_id": str(role.id), "name": role.name, "permissions": sorted(payload.permission_codes)},
    )
    await db.commit()
    return RoleOut(
        id=role.id,
        name=role.name,
        description=role.description,
        is_system=False,
        permissions=sorted(set(payload.permission_codes)),
    )


@router.patch("/roles/{role_id}", response_model=RoleOut)
async def update_role(
    role_id: uuid.UUID,
    payload: UpdateRoleRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("roles:update")),
    db: AsyncSession = Depends(get_db),
):
    role = await rbac_service.update_role(
        db,
        ctx.tenant.id,
        role_id,
        payload.name,
        payload.description,
        set(payload.permission_codes) if payload.permission_codes is not None else None,
        ctx.permissions,
        ctx.role.id if ctx.role else None,
    )
    await record_audit_event(
        db,
        "role.updated",
        user_id=ctx.actor_id,
        tenant_id=ctx.tenant.id,
        meta=RequestMeta.from_request(request),
        details={"role_id": str(role.id), "fields": sorted(payload.model_dump(exclude_none=True))},
    )
    await db.commit()
    return RoleOut(
        id=role.id,
        name=role.name,
        description=role.description,
        is_system=role.is_system,
        permissions=sorted(await rbac_service.get_role_permissions(db, role.id)),
    )


@router.delete("/roles/{role_id}", response_model=MessageResponse)
async def delete_role(
    role_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("roles:delete")),
    db: AsyncSession = Depends(get_db),
):
    await rbac_service.delete_role(db, ctx.tenant.id, role_id)
    await record_audit_event(
        db,
        "role.deleted",
        user_id=ctx.actor_id,
        tenant_id=ctx.tenant.id,
        meta=RequestMeta.from_request(request),
        details={"role_id": str(role_id)},
    )
    await db.commit()
    return MessageResponse(message="Role deleted.")
