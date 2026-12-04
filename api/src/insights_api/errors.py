"""One error format for everything: RFC 9457 ``application/problem+json``.

HTTP exceptions, request validation errors, domain errors raised by services
and unhandled exceptions all leave the API in the same shape, always carrying
the request id so a person can quote it and an operator can find the log line.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from http import HTTPStatus
from typing import Any, ClassVar

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from insights_api.logging import request_id_var

PROBLEM_MEDIA_TYPE = "application/problem+json"

_LOCATION_PREFIXES = frozenset({"body", "query", "path", "header", "cookie"})


class AppError(Exception):
    """A domain error with a fixed HTTP status. Services raise these; never HTTPException."""

    status: ClassVar[int] = 500

    def __init__(self, detail: str, *, headers: Mapping[str, str] | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        self.headers = dict(headers or {})


class UnauthorizedError(AppError):
    status = 401

    def __init__(self, detail: str = "Missing or invalid bearer token.") -> None:
        super().__init__(detail, headers={"WWW-Authenticate": 'Bearer error="invalid_token"'})


class ForbiddenError(AppError):
    status = 403


class NotFoundError(AppError):
    status = 404


class ConflictError(AppError):
    status = 409


class PayloadTooLargeError(AppError):
    status = 413


class ServiceUnavailableError(AppError):
    status = 503


def problem_response(
    *,
    status: int,
    detail: str | None,
    instance: str,
    errors: Sequence[Mapping[str, str]] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": "about:blank",
        "title": HTTPStatus(status).phrase,
        "status": status,
        "detail": detail,
        "instance": instance,
        "request_id": request_id_var.get(),
    }
    if errors is not None:
        body["errors"] = [dict(e) for e in errors]
    return JSONResponse(body, status_code=status, media_type=PROBLEM_MEDIA_TYPE, headers=headers)


def _field_name(loc: Sequence[str | int]) -> str:
    parts = list(loc)
    if len(parts) > 1 and parts[0] in _LOCATION_PREFIXES:
        parts = parts[1:]
    return ".".join(str(p) for p in parts)


async def _handle_app_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)
    return problem_response(
        status=exc.status, detail=exc.detail, instance=request.url.path, headers=exc.headers
    )


async def _handle_http_exception(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    detail = exc.detail if isinstance(exc.detail, str) else None
    return problem_response(
        status=exc.status_code, detail=detail, instance=request.url.path, headers=exc.headers
    )


async def _handle_validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    errors = [{"field": _field_name(e["loc"]), "message": str(e["msg"])} for e in exc.errors()]
    return problem_response(
        status=422,
        detail="The request is not valid.",
        instance=request.url.path,
        errors=errors,
    )


def install_error_handlers(app: FastAPI) -> None:
    """Register handlers. Unhandled exceptions are caught by ``RequestContextMiddleware``."""
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
