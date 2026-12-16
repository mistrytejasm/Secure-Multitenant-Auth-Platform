from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field


def _password_policy(value: str) -> str:
    """>= 12 chars and at least 3 character classes (or a 16+ char passphrase)."""
    if len(value) < 12:
        raise ValueError("Password must be at least 12 characters long.")
    classes = sum(
        [
            any(c.islower() for c in value),
            any(c.isupper() for c in value),
            any(c.isdigit() for c in value),
            any(not c.isalnum() for c in value),
        ]
    )
    if len(value) < 16 and classes < 3:
        raise ValueError(
            "Use at least 3 of: lowercase, uppercase, digits, symbols - or a passphrase of 16+ characters."
        )
    if len(set(value)) < 5:
        raise ValueError("Password is too repetitive.")
    return value


StrongPassword = Annotated[str, Field(min_length=12, max_length=128), AfterValidator(_password_policy)]
OpaqueToken = Annotated[str, Field(min_length=20, max_length=200)]


class StrictModel(BaseModel):
    # Reject unknown fields (mass-assignment / BOPLA protection).
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class RegisterRequest(StrictModel):
    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: StrongPassword
    company_name: str = Field(min_length=2, max_length=150)


class MessageResponse(BaseModel):
    message: str


RegisterResponse = MessageResponse


class VerifyEmailRequest(StrictModel):
    token: OpaqueToken


class EmailRequest(StrictModel):
    email: EmailStr


class LoginRequest(StrictModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    tenant_slug: str | None = Field(default=None, min_length=2, max_length=200)


class TenantChoice(BaseModel):
    slug: str
    name: str
    role: str


class TokenResponse(BaseModel):
    access_token: str
    # Omitted when the client asked for cookie transport (browser): the refresh
    # token then lives only in an HttpOnly cookie.
    refresh_token: str | None = None
    token_type: str = "bearer"
    expires_in: int


class LoginResponse(BaseModel):
    """Exactly one of: tokens, an MFA challenge, or a tenant choice."""

    status: str  # "authenticated" | "mfa_required" | "tenant_selection_required"
    access_token: str | None = None
    refresh_token: str | None = None
    token_type: str | None = None
    expires_in: int | None = None
    mfa_token: str | None = None
    tenants: list[TenantChoice] | None = None


class MfaLoginRequest(StrictModel):
    mfa_token: str = Field(min_length=20, max_length=2000)
    code: str | None = Field(default=None, min_length=6, max_length=8)
    recovery_code: str | None = Field(default=None, min_length=8, max_length=32)


class RefreshRequest(StrictModel):
    refresh_token: OpaqueToken | None = None


class LogoutRequest(StrictModel):
    refresh_token: OpaqueToken | None = None


class SwitchTenantRequest(StrictModel):
    tenant_slug: str = Field(min_length=2, max_length=200)


class ResetPasswordRequest(StrictModel):
    token: OpaqueToken
    new_password: StrongPassword


class ChangePasswordRequest(StrictModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: StrongPassword
