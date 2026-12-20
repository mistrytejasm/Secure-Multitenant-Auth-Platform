"""Request ID propagation + security headers, as pure ASGI middleware.

Why pure ASGI (not ``BaseHTTPMiddleware``): ``BaseHTTPMiddleware`` wraps the
response body in an extra task/queue, which interferes with streaming
(Server-Sent Events) and with detecting client disconnects. A plain ASGI
middleware only edits the ``http.response.start`` message and passes body
chunks straight through.

Request ID: reuse a safe incoming ``X-Request-ID`` (so a trace spans the load
balancer, the API and workers) or generate a UUID. It is stored in a
contextvar, so every log line of this request carries it, and returned in the
response header so users can quote it in support tickets.
"""

import re
import uuid

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import settings
from app.core.logging import request_id_ctx

_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = ""
        for name, value in scope.get("headers", []):
            if name == b"x-request-id":
                incoming = value.decode("latin-1")
                break
        req_id = incoming if _SAFE_ID.match(incoming) else str(uuid.uuid4())  # no log injection
        token = request_id_ctx.set(req_id)
        path = scope.get("path", "")

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                h["X-Request-ID"] = req_id
                h["X-Content-Type-Options"] = "nosniff"
                h["X-Frame-Options"] = "DENY"
                h["Referrer-Policy"] = "strict-origin-when-cross-origin"
                h["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
                h["Cross-Origin-Opener-Policy"] = "same-origin"
                if path.startswith("/api/"):
                    h["Cache-Control"] = "no-store"
                    h["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
                if settings.COOKIE_SECURE:
                    h["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            request_id_ctx.reset(token)
