"""Liveness and readiness probes. Unauthenticated, and they reveal nothing about tenants."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from insights_api.logging import get_logger
from insights_api.schemas import HealthOut, ReadinessOut
from insights_api.state import AppState, get_app_state

router = APIRouter(tags=["health"])
_log = get_logger(__name__)


@router.get("/healthz")
async def healthz(state: Annotated[AppState, Depends(get_app_state)]) -> HealthOut:
    return HealthOut(status="ok", build=state.settings.build_commit)


@router.get("/readyz", response_model=ReadinessOut, responses={503: {"model": ReadinessOut}})
async def readyz(state: Annotated[AppState, Depends(get_app_state)]) -> JSONResponse:
    try:
        await state.database.ping()
    except Exception as exc:  # any failure means "not ready"; the reason goes to the log
        _log.warning("readiness_check_failed", check="database", error=type(exc).__name__)
        body = ReadinessOut(status="unavailable", checks={"database": "error"})
        return JSONResponse(body.model_dump(), status_code=503)
    return JSONResponse(ReadinessOut(status="ok", checks={"database": "ok"}).model_dump())
