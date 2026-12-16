import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_current_user, require_permission
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import MessageResponse
from app.schemas.rbac import (
    AcceptInviteRequest,
    AcceptInviteResponse,
    InvitationOut,
    InviteMemberRequest,
    MemberOut,
    UpdateMembershipRequest,
)
from app.services import email_service, membership_service
from app.services.audit_service import RequestMeta, record_audit_event

router = APIRouter(tags=["Members & Invitations"])


def _actor_membership(ctx: AuthContext) -> uuid.UUID | None:
    return ctx.membership.id if ctx.membership else None


@router.get("/memberships", response_model=list[MemberOut])
async def list_members(
    ctx: AuthContext = Depends(require_permission("memberships:read")), db: AsyncSession = Depends(get_db)
):
    return await membership_service.list_members(db, ctx.tenant.id)


@router.patch("/memberships/{membership_id}", response_model=MemberOut)
async def update_membership(
    membership_id: uuid.UUID,
    payload: UpdateMembershipRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("memberships:update")),
    db: AsyncSession = Depends(get_db),
):
    m = await membership_service.update_membership(
        db,
        tenant_id=ctx.tenant.id,
        membership_id=membership_id,
        role_id=payload.role_id,
        status=payload.status,
        actor_membership_id=_actor_membership(ctx),
        actor_permissions=ctx.permissions,
    )
    await record_audit_event(
        db,
        "membership.updated",
        user_id=ctx.actor_id,
        tenant_id=ctx.tenant.id,
        meta=RequestMeta.from_request(request),
        details={"membership_id": str(m.id), **payload.model_dump(mode="json", exclude_none=True)},
    )
    await db.commit()
    members = await membership_service.list_members(db, ctx.tenant.id)
    return next(x for x in members if x["id"] == m.id)


@router.delete("/memberships/{membership_id}", response_model=MessageResponse)
async def remove_membership(
    membership_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("memberships:remove")),
    db: AsyncSession = Depends(get_db),
):
    await membership_service.remove_membership(
        db,
        tenant_id=ctx.tenant.id,
        membership_id=membership_id,
        actor_membership_id=_actor_membership(ctx),
        actor_permissions=ctx.permissions,
    )
    await record_audit_event(
        db,
        "membership.removed",
        user_id=ctx.actor_id,
        tenant_id=ctx.tenant.id,
        meta=RequestMeta.from_request(request),
        details={"membership_id": str(membership_id)},
    )
    await db.commit()
    return MessageResponse(message="Member removed.")


# ------------------------------------------------------------------ invitations
@router.get("/invitations", response_model=list[InvitationOut])
async def list_invitations(
    ctx: AuthContext = Depends(require_permission("memberships:invite")), db: AsyncSession = Depends(get_db)
):
    return await membership_service.list_invitations(db, ctx.tenant.id)


@router.post("/invitations", response_model=InvitationOut, status_code=status.HTTP_201_CREATED)
@router.post(
    "/memberships/invite",
    response_model=InvitationOut,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
async def invite_member(
    payload: InviteMemberRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    ctx: AuthContext = Depends(require_permission("memberships:invite")),
    db: AsyncSession = Depends(get_db),
):
    inv, raw = await membership_service.invite(
        db,
        tenant_id=ctx.tenant.id,
        email=str(payload.email),
        role_id=payload.role_id,
        inviter_id=ctx.actor_id,
        actor_permissions=ctx.permissions,
    )
    await record_audit_event(
        db,
        "membership.invited",
        user_id=ctx.actor_id,
        tenant_id=ctx.tenant.id,
        meta=RequestMeta.from_request(request),
        details={"email": inv.email, "role_id": str(inv.role_id)},
    )
    await db.commit()
    inviter = ctx.user.name if ctx.user else "An administrator"
    background_tasks.add_task(email_service.send_invitation_email, inv.email, ctx.tenant.name, inviter, raw)
    # The raw token is delivered only by email, never in the API response.
    invitations = await membership_service.list_invitations(db, ctx.tenant.id)
    return next(x for x in invitations if x["id"] == inv.id)


@router.delete("/invitations/{invitation_id}", response_model=MessageResponse)
async def revoke_invitation(
    invitation_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("memberships:invite")),
    db: AsyncSession = Depends(get_db),
):
    await membership_service.revoke_invitation(db, ctx.tenant.id, invitation_id)
    await record_audit_event(
        db,
        "membership.invitation_revoked",
        user_id=ctx.actor_id,
        tenant_id=ctx.tenant.id,
        meta=RequestMeta.from_request(request),
        details={"invitation_id": str(invitation_id)},
    )
    await db.commit()
    return MessageResponse(message="Invitation revoked.")


@router.post("/invitations/accept", response_model=AcceptInviteResponse)
@router.post("/memberships/accept-invite", response_model=AcceptInviteResponse, include_in_schema=False)
async def accept_invitation(
    payload: AcceptInviteRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    inv, tenant = await membership_service.accept_invitation(db, user, payload.token)
    await record_audit_event(
        db,
        "membership.accepted",
        user_id=user.id,
        tenant_id=inv.tenant_id,
        meta=RequestMeta.from_request(request),
    )
    await db.commit()
    return AcceptInviteResponse(
        message=f"You joined {tenant.name}.", tenant_slug=tenant.slug, tenant_name=tenant.name
    )
