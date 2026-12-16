import hashlib
import uuid

import jwt
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.cookies import clear_auth_cookies, refresh_token_from, set_auth_cookies, wants_cookie
from app.api.deps import AuthContext, bearer_scheme, get_current_user, get_redis, get_user_context
from app.core.config import settings
from app.core.rate_limit import client_ip, enforce_rate_limit, reset_rate_limit
from app.core.security import decode_access_token, decode_token
from app.core.token_store import revoke_jti
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import (
    ChangePasswordRequest,
    EmailRequest,
    LoginRequest,
    LoginResponse,
    LogoutRequest,
    MessageResponse,
    MfaLoginRequest,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
    SwitchTenantRequest,
    TokenResponse,
    VerifyEmailRequest,
)
from app.schemas.user import SessionOut
from app.services import auth_service, email_service
from app.services.audit_service import RequestMeta

router = APIRouter(prefix="/auth", tags=["Authentication"])

GENERIC_EMAIL_SENT = "If the address is registered, you will receive an email shortly."


def _token_response(request: Request, response: Response, tokens: auth_service.IssuedTokens) -> TokenResponse:
    if wants_cookie(request):
        set_auth_cookies(response, tokens.refresh_token)
        return TokenResponse(access_token=tokens.access_token, expires_in=tokens.expires_in)
    return TokenResponse(
        access_token=tokens.access_token, refresh_token=tokens.refresh_token, expires_in=tokens.expires_in
    )


def _email_key(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()[:24]


# ---------------------------------------------------------------- registration
@router.post("/register", response_model=MessageResponse, status_code=status.HTTP_202_ACCEPTED)
async def register(
    payload: RegisterRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    await enforce_rate_limit(
        request, f"register:{client_ip(request)}", settings.RATE_LIMIT_REGISTER_PER_IP, 3600
    )
    created = await auth_service.register_user(
        db,
        name=payload.name,
        email=str(payload.email),
        password=payload.password,
        company_name=payload.company_name,
        meta=RequestMeta.from_request(request),
    )
    if created is None:  # already registered: same response, owner gets a heads-up email
        background_tasks.add_task(email_service.send_account_exists_email, str(payload.email).strip().lower())
    else:
        user, token = created
        background_tasks.add_task(email_service.send_verification_email, user.email, token)
    return MessageResponse(message="Registration received. Check your email to verify your account.")


@router.post("/verify-email", response_model=MessageResponse)
async def verify_email(payload: VerifyEmailRequest, request: Request, db: AsyncSession = Depends(get_db)):
    await enforce_rate_limit(request, f"verify:{client_ip(request)}", settings.RATE_LIMIT_EMAIL_PER_IP, 900)
    if not await auth_service.verify_email(db, payload.token):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid or expired verification link.")
    return MessageResponse(message="Email verified successfully. You can now sign in.")


@router.post("/resend-verification", response_model=MessageResponse, status_code=status.HTTP_202_ACCEPTED)
async def resend_verification(
    payload: EmailRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    await enforce_rate_limit(request, f"resend:{client_ip(request)}", settings.RATE_LIMIT_EMAIL_PER_IP, 900)
    await enforce_rate_limit(request, f"resend-acct:{_email_key(payload.email)}", 3, 900)
    result = await auth_service.create_verification_token(db, str(payload.email))
    if result:
        background_tasks.add_task(email_service.send_verification_email, *result)
    return MessageResponse(message=GENERIC_EMAIL_SENT)


# ---------------------------------------------------------------------- login
@router.post("/login", response_model=LoginResponse, response_model_exclude_none=True)
async def login(
    payload: LoginRequest, request: Request, response: Response, db: AsyncSession = Depends(get_db)
):
    ip = client_ip(request)
    account_key = f"login:{ip}:{_email_key(payload.email)}"
    await enforce_rate_limit(request, f"login-ip:{ip}", settings.RATE_LIMIT_LOGIN_PER_IP, 900)
    await enforce_rate_limit(request, account_key, settings.RATE_LIMIT_LOGIN_PER_ACCOUNT, 900)

    result = await auth_service.login(
        db,
        email=str(payload.email),
        password=payload.password,
        tenant_slug=payload.tenant_slug,
        meta=RequestMeta.from_request(request),
    )
    await reset_rate_limit(request, account_key)  # password was correct

    if isinstance(result, auth_service.TenantSelection):
        return LoginResponse(status="tenant_selection_required", tenants=result.tenants)
    if isinstance(result, auth_service.MfaChallenge):
        return LoginResponse(status="mfa_required", mfa_token=result.mfa_token)
    tokens = _token_response(request, response, result)
    return LoginResponse(status="authenticated", **tokens.model_dump())


@router.post("/login/mfa", response_model=LoginResponse, response_model_exclude_none=True)
async def login_mfa(
    payload: MfaLoginRequest, request: Request, response: Response, db: AsyncSession = Depends(get_db)
):
    if not payload.code and not payload.recovery_code:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Provide an authentication code or recovery code."
        )
    try:
        subject = decode_token(payload.mfa_token, "mfa_challenge")["sub"]
    except jwt.InvalidTokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "MFA challenge is invalid or expired.") from None
    await enforce_rate_limit(request, f"mfa-login:{subject}", settings.RATE_LIMIT_MFA_PER_USER, 300)

    tokens = await auth_service.complete_mfa_login(
        db,
        get_redis(request),
        mfa_token=payload.mfa_token,
        code=payload.code,
        recovery_code=payload.recovery_code,
        meta=RequestMeta.from_request(request),
    )
    out = _token_response(request, response, tokens)
    return LoginResponse(status="authenticated", **out.model_dump())


@router.post("/switch-tenant", response_model=TokenResponse, response_model_exclude_none=True)
async def switch_tenant(
    payload: SwitchTenantRequest,
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    tokens = await auth_service.switch_tenant(
        db, user, payload.tenant_slug, RequestMeta.from_request(request)
    )
    return _token_response(request, response, tokens)


# -------------------------------------------------------------- refresh/logout
@router.post("/refresh", response_model=TokenResponse, response_model_exclude_none=True)
async def refresh(
    request: Request,
    response: Response,
    payload: RefreshRequest | None = None,
    db: AsyncSession = Depends(get_db),
):
    await enforce_rate_limit(request, f"refresh:{client_ip(request)}", settings.RATE_LIMIT_REFRESH_PER_IP, 60)
    raw, _ = refresh_token_from(request, payload.refresh_token if payload else None)
    if not raw:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token missing.")
    tokens = await auth_service.refresh_session(db, raw, RequestMeta.from_request(request))
    return _token_response(request, response, tokens)


@router.post("/logout", response_model=MessageResponse)
async def logout(
    request: Request,
    response: Response,
    payload: LogoutRequest | None = None,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
):
    raw, _ = refresh_token_from(request, payload.refresh_token if payload else None)
    if raw:
        await auth_service.logout(db, raw, RequestMeta.from_request(request))
    if credentials is not None:  # also kill the presented access token immediately
        try:
            claims = decode_access_token(credentials.credentials)
            await revoke_jti(get_redis(request), claims["jti"], claims["exp"])
        except jwt.InvalidTokenError:
            pass
    clear_auth_cookies(response)
    return MessageResponse(message="Logged out successfully.")


@router.post("/logout-all", response_model=MessageResponse)
async def logout_all(
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await auth_service.logout_all(db, get_redis(request), user, RequestMeta.from_request(request))
    clear_auth_cookies(response)
    return MessageResponse(message="All sessions have been signed out.")


@router.get("/sessions", response_model=list[SessionOut])
async def list_sessions(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    current = await auth_service.family_for_refresh_token(
        db, request.cookies.get(settings.REFRESH_COOKIE_NAME)
    )
    return await auth_service.list_sessions(db, user.id, current)


@router.delete("/sessions/{session_id}", response_model=MessageResponse)
async def revoke_session(
    session_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await auth_service.revoke_session(db, user, session_id, RequestMeta.from_request(request))
    return MessageResponse(message="Session revoked.")


# ------------------------------------------------------------------ passwords
@router.post("/forgot-password", response_model=MessageResponse, status_code=status.HTTP_202_ACCEPTED)
async def forgot_password(
    payload: EmailRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    await enforce_rate_limit(request, f"forgot:{client_ip(request)}", settings.RATE_LIMIT_EMAIL_PER_IP, 900)
    await enforce_rate_limit(request, f"forgot-acct:{_email_key(payload.email)}", 3, 900)
    result = await auth_service.request_password_reset(
        db, str(payload.email), RequestMeta.from_request(request)
    )
    if result:
        background_tasks.add_task(email_service.send_password_reset_email, *result)
    return MessageResponse(message=GENERIC_EMAIL_SENT)


@router.post("/reset-password", response_model=MessageResponse)
async def reset_password(payload: ResetPasswordRequest, request: Request, db: AsyncSession = Depends(get_db)):
    await enforce_rate_limit(request, f"reset:{client_ip(request)}", settings.RATE_LIMIT_EMAIL_PER_IP, 900)
    await auth_service.reset_password(
        db, get_redis(request), payload.token, payload.new_password, RequestMeta.from_request(request)
    )
    return MessageResponse(message="Password reset successfully. Please sign in with your new password.")


@router.post("/change-password", response_model=TokenResponse, response_model_exclude_none=True)
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(get_user_context),
    db: AsyncSession = Depends(get_db),
):
    await enforce_rate_limit(request, f"chpw:{ctx.user.id}", settings.RATE_LIMIT_MFA_PER_USER, 300)
    tokens = await auth_service.change_password(
        db,
        get_redis(request),
        ctx.user,
        ctx.tenant.id,
        payload.current_password,
        payload.new_password,
        RequestMeta.from_request(request),
    )
    return _token_response(request, response, tokens)
