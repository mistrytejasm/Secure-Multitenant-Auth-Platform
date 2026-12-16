from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_redis
from app.core.config import settings
from app.core.rate_limit import enforce_rate_limit
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import MessageResponse
from app.schemas.user import (
    MfaCodeRequest,
    MfaDisableRequest,
    MfaRecoveryCodesResponse,
    MfaRegenerateRequest,
    MfaSetupResponse,
    MfaStatus,
)
from app.services import mfa_service
from app.services.audit_service import RequestMeta, record_audit_event

router = APIRouter(prefix="/mfa", tags=["MFA"])


async def _limit(request: Request, user: User) -> None:
    await enforce_rate_limit(request, f"mfa:{user.id}", settings.RATE_LIMIT_MFA_PER_USER, 300)


@router.get("/status", response_model=MfaStatus)
async def mfa_status(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    remaining = await mfa_service.remaining_recovery_codes(db, user) if user.mfa_enabled else 0
    return MfaStatus(enabled=user.mfa_enabled, recovery_codes_remaining=remaining)


@router.post("/setup", response_model=MfaSetupResponse)
async def setup(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    data = await mfa_service.begin_enrollment(db, user)
    await db.commit()
    return MfaSetupResponse(**data)


@router.post("/verify-setup", response_model=MfaRecoveryCodesResponse)
async def verify_setup(
    payload: MfaCodeRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _limit(request, user)
    codes = await mfa_service.confirm_enrollment(db, get_redis(request), user, payload.code)
    await record_audit_event(db, "mfa.enabled", user_id=user.id, meta=RequestMeta.from_request(request))
    await db.commit()
    return MfaRecoveryCodesResponse(
        message="MFA enabled. Store these recovery codes safely.", recovery_codes=codes
    )


@router.post("/disable", response_model=MessageResponse)
async def disable(
    payload: MfaDisableRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _limit(request, user)
    await mfa_service.disable(
        db, get_redis(request), user, payload.password, payload.code, payload.recovery_code
    )
    await record_audit_event(db, "mfa.disabled", user_id=user.id, meta=RequestMeta.from_request(request))
    await db.commit()
    return MessageResponse(message="MFA disabled.")


@router.post("/recovery-codes", response_model=MfaRecoveryCodesResponse)
async def regenerate_recovery_codes(
    payload: MfaRegenerateRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _limit(request, user)
    codes = await mfa_service.regenerate_recovery_codes(
        db, get_redis(request), user, payload.password, payload.code
    )
    await record_audit_event(
        db, "mfa.recovery_codes_regenerated", user_id=user.id, meta=RequestMeta.from_request(request)
    )
    await db.commit()
    return MfaRecoveryCodesResponse(message="New recovery codes generated.", recovery_codes=codes)
