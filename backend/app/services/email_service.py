"""Transactional email.

Backends (``EMAIL_BACKEND``):
* ``smtp``    - real delivery (Mailpit locally: http://localhost:8025).
* ``console`` - logs that an email was sent, WITHOUT the link/token.
* ``memory``  - appends to :data:`outbox` (tests only).

Raw tokens only ever appear in the email body; they are never logged.
"""

import asyncio
import logging
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from urllib.parse import quote

from app.core.config import settings

logger = logging.getLogger(__name__)


@dataclass
class SentEmail:
    to: str
    subject: str
    body: str
    kind: str
    token: str | None = None


outbox: list[SentEmail] = []


def _send_smtp(msg: EmailMessage) -> None:
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as smtp:
        if settings.SMTP_STARTTLS:
            smtp.starttls()
        if settings.SMTP_USERNAME:
            smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
        smtp.send_message(msg)


async def _send(to: str, subject: str, body: str, kind: str, token: str | None = None) -> None:
    if settings.EMAIL_BACKEND == "memory":
        outbox.append(SentEmail(to=to, subject=subject, body=body, kind=kind, token=token))
        return
    if settings.EMAIL_BACKEND == "console":
        logger.info("Email (%s) to %s: %s [link omitted]", kind, to, subject)
        return
    msg = EmailMessage()
    msg["From"] = settings.SMTP_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        await asyncio.to_thread(_send_smtp, msg)
        logger.info("Email (%s) delivered to SMTP for %s", kind, to)
    except Exception as exc:  # delivery must not break the request flow
        logger.error("Email (%s) delivery failed: %s", kind, type(exc).__name__)


def _link(path: str, token: str) -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}{path}?token={quote(token)}"


async def send_verification_email(email: str, token: str) -> None:
    link = _link("/verify-email", token)
    await _send(
        email,
        "Verify your email address",
        f"Welcome!\n\nConfirm your email address by opening this link "
        f"(valid for {settings.EMAIL_VERIFICATION_EXPIRE_MINUTES} minutes):\n\n{link}\n\n"
        "If you did not create an account, ignore this email.",
        "verify_email",
        token,
    )


async def send_account_exists_email(email: str) -> None:
    await _send(
        email,
        "You already have an account",
        "Someone (hopefully you) tried to create a new account with this email address, "
        "but it is already registered.\n\n"
        f"Sign in: {settings.FRONTEND_URL}/login\n"
        f"Forgot your password? {settings.FRONTEND_URL}/forgot-password\n\n"
        "If this wasn't you, you can ignore this email. Your account has not been changed.",
        "account_exists",
    )


async def send_password_reset_email(email: str, token: str) -> None:
    link = _link("/reset-password", token)
    await _send(
        email,
        "Reset your password",
        f"A password reset was requested for your account.\n\nReset it here "
        f"(valid for {settings.PASSWORD_RESET_EXPIRE_MINUTES} minutes):\n\n{link}\n\n"
        "If you did not request this, you can ignore this email.",
        "password_reset",
        token,
    )


async def send_invitation_email(email: str, tenant_name: str, inviter_name: str, token: str) -> None:
    link = _link("/accept-invite", token)
    await _send(
        email,
        f"You've been invited to {tenant_name}",
        f"{inviter_name} invited you to join {tenant_name}.\n\nAccept the invitation "
        f"(valid for {settings.INVITATION_EXPIRE_DAYS} days):\n\n{link}\n\n"
        "You will need to sign in or create an account with this email address.",
        "invitation",
        token,
    )
