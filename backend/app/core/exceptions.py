"""Application exceptions and the standard HTTP error format.

Every error response has this shape (``detail`` is kept for backward
compatibility with the existing auth frontend)::

    {
      "detail": "Document not found.",
      "error": {
        "code": "not_found",
        "message": "Document not found."
      }
    }

The request ID is in the ``X-Request-ID`` response header (not the body, so
equivalent errors - e.g. "wrong password" vs "unknown user" - stay
byte-identical and can't be told apart). 500 responses also include it in the
body to make support tickets easy.

Validation errors keep FastAPI's list in ``detail`` and add the envelope.
Unhandled exceptions return a generic 500: stack traces never reach clients.
"""

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import request_id_ctx

logger = logging.getLogger(__name__)

_CODE_BY_STATUS = {
    400: "bad_request",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "validation_error",
    429: "rate_limited",
    500: "internal_error",
    502: "upstream_error",
    503: "service_unavailable",
    504: "upstream_timeout",
}


class DomainError(Exception):
    """Business-rule violation raised by services; mapped to an HTTP error.

    Args:
        detail: safe, user-facing message.
        status_code: overrides the class default.
        headers: extra response headers (e.g. ``Retry-After``).
        code: machine-readable error code; defaults from the status.
    """

    status_code = status.HTTP_400_BAD_REQUEST
    code: str | None = None

    def __init__(
        self,
        detail: str,
        status_code: int | None = None,
        headers: dict | None = None,
        code: str | None = None,
    ):
        super().__init__(detail)
        self.detail = detail
        self.headers = headers
        if status_code is not None:
            self.status_code = status_code
        if code is not None:
            self.code = code


class NotFoundError(DomainError):
    status_code = status.HTTP_404_NOT_FOUND


class ConflictError(DomainError):
    status_code = status.HTTP_409_CONFLICT


class PermissionDeniedError(DomainError):
    status_code = status.HTTP_403_FORBIDDEN


class AuthenticationError(DomainError):
    status_code = status.HTTP_401_UNAUTHORIZED


class PayloadTooLargeError(DomainError):
    status_code = status.HTTP_413_CONTENT_TOO_LARGE


class UnsupportedMediaError(DomainError):
    status_code = status.HTTP_415_UNSUPPORTED_MEDIA_TYPE


class RateLimitedError(DomainError):
    """Raised when a rate limit or concurrency limit rejects the request."""

    status_code = status.HTTP_429_TOO_MANY_REQUESTS


class QuotaExceededError(DomainError):
    """Raised when a tenant quota (storage, tokens) would be exceeded."""

    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "quota_exceeded"


class ServiceUnavailableError(DomainError):
    """A dependency (Redis, broker, provider) is unavailable."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE


class UpstreamError(DomainError):
    """An external provider (LLM, embeddings) failed after retries."""

    status_code = status.HTTP_502_BAD_GATEWAY


def error_body(status_code: int, message: str, detail=None, code: str | None = None) -> dict:
    """Build the standard error envelope."""
    return {
        "detail": message if detail is None else detail,
        "error": {
            "code": code or _CODE_BY_STATUS.get(status_code, "error"),
            "message": message,
        },
    }


def register_exception_handlers(app: FastAPI) -> None:
    """Install handlers that render every error in the standard format."""

    @app.exception_handler(DomainError)
    async def _domain_error(_: Request, exc: DomainError):
        return JSONResponse(
            error_body(exc.status_code, exc.detail, code=exc.code),
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException):
        message = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return JSONResponse(
            error_body(exc.status_code, message, detail=exc.detail),
            status_code=exc.status_code,
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError):
        # Pydantic error dicts may contain non-JSON values (e.g. exceptions in ctx).
        errors = [
            {k: v for k, v in e.items() if k in ("type", "loc", "msg")} for e in exc.errors()
        ]
        return JSONResponse(
            error_body(422, "Request validation failed.", detail=errors),
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):
        # Never leak stack traces or DB errors to clients.
        logger.exception("Unhandled error: %s", type(exc).__name__)
        return JSONResponse(
            {**error_body(500, "Internal server error."), "request_id": request_id_ctx.get()},
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
