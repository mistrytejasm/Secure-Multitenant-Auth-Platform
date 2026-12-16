"""Browser token transport.

Browsers send ``X-Token-Transport: cookie``. For them the refresh token is
stored only in an HttpOnly, SameSite=Strict cookie scoped to ``/api/v1/auth``
and never returned in a JSON body. Cookie-authenticated state changes
(refresh / logout) require a double-submit CSRF token: the ``csrf_token``
cookie value must be echoed in the ``X-CSRF-Token`` header.

Non-browser API clients omit the header and receive the refresh token in the body.
"""

from fastapi import HTTPException, Request, Response, status

from app.core.config import settings
from app.core.security import constant_time_equals, generate_token

REFRESH_COOKIE_PATH = "/api/v1/auth"


def wants_cookie(request: Request) -> bool:
    return request.headers.get("x-token-transport", "").lower() == "cookie"


def set_auth_cookies(response: Response, refresh_token: str) -> None:
    common = {"secure": settings.COOKIE_SECURE, "samesite": "strict", "domain": settings.COOKIE_DOMAIN}
    response.set_cookie(
        settings.REFRESH_COOKIE_NAME,
        refresh_token,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        httponly=True,
        path=REFRESH_COOKIE_PATH,
        **common,
    )
    response.set_cookie(
        settings.CSRF_COOKIE_NAME,
        generate_token(24),
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        httponly=False,  # readable by the SPA so it can echo it in X-CSRF-Token
        path="/",
        **common,
    )


def clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(
        settings.REFRESH_COOKIE_NAME, path=REFRESH_COOKIE_PATH, domain=settings.COOKIE_DOMAIN
    )
    response.delete_cookie(settings.CSRF_COOKIE_NAME, path="/", domain=settings.COOKIE_DOMAIN)


def refresh_token_from(request: Request, body_token: str | None) -> tuple[str | None, bool]:
    """Return (refresh_token, came_from_cookie). Enforces CSRF for the cookie path."""
    if body_token:
        return body_token, False
    cookie = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    if not cookie:
        return None, False
    csrf_cookie = request.cookies.get(settings.CSRF_COOKIE_NAME, "")
    csrf_header = request.headers.get("x-csrf-token", "")
    if not csrf_cookie or not csrf_header or not constant_time_equals(csrf_cookie, csrf_header):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "CSRF validation failed.")
    return cookie, True
