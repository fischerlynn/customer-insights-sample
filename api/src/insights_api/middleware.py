"""Pure ASGI middleware: request id, access log, last-resort error handler, body limit.

Written as raw ASGI rather than ``BaseHTTPMiddleware`` so that context
variables set here are visible to the endpoint and so an unhandled exception
can still be turned into a problem response that carries ``X-Request-ID``
(Starlette's own server-error handler sits outside every user middleware and
would answer without it).
"""

from __future__ import annotations

import re
import time
import uuid

from fastapi import HTTPException
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from insights_api.errors import problem_response
from insights_api.logging import get_logger, request_id_var

REQUEST_ID_HEADER = "X-Request-ID"
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")

_access_log = get_logger("insights_api.access")
_error_log = get_logger("insights_api.errors")


def _request_id(scope: Scope) -> str:
    """Reuse a well-formed incoming id (from a proxy) so one request has one id end to end."""
    incoming = Headers(scope=scope).get(REQUEST_ID_HEADER)
    if incoming and _SAFE_REQUEST_ID.match(incoming):
        return incoming
    return uuid.uuid4().hex


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _request_id(scope)
        token = request_id_var.set(request_id)
        status = 500
        response_started = False
        started_at = time.perf_counter()

        async def send_with_request_id(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception:
            _error_log.exception("unhandled_exception", path=scope["path"])
            if response_started:
                raise
            response = problem_response(
                status=500, detail="An unexpected error occurred.", instance=scope["path"]
            )
            await response(scope, receive, send_with_request_id)
        finally:
            # The auth dependency records who called in the request state; the
            # state dict is shared with this scope, so it is readable here.
            state = scope.get("state") or {}
            _access_log.info(
                "request",
                method=scope["method"],
                path=scope["path"],
                status=status,
                duration_ms=round((time.perf_counter() - started_at) * 1000, 1),
                tenant_id=state.get("tenant_id"),
                subject=state.get("subject"),
            )
            request_id_var.reset(token)


class BodySizeLimitMiddleware:
    """Refuse request bodies over ``max_bytes`` before they are buffered or spooled."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    def _detail(self) -> str:
        return f"The request body exceeds the limit of {self.max_bytes} bytes."

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        declared = Headers(scope=scope).get("content-length", "")
        if declared.isdigit() and int(declared) > self.max_bytes:
            response = problem_response(status=413, detail=self._detail(), instance=scope["path"])
            await response(scope, receive, send)
            return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    # FastAPI re-raises HTTPException from body parsing unchanged,
                    # so this reaches the problem+json handler as a 413.
                    raise HTTPException(status_code=413, detail=self._detail())
            return message

        await self.app(scope, limited_receive, send)
