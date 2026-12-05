"""Build records: one build with its stages, and a live stream of its stages."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from insights_api.auth.dependencies import CurrentPrincipal
from insights_api.errors import NotFoundError
from insights_api.routers.deps import State
from insights_api.schemas import BuildOut
from insights_api.services import builds

router = APIRouter(prefix="/builds", tags=["builds"])

EVENT_STREAM = "text/event-stream"


@router.get("/{build_id}")
async def get_build(build_id: UUID, principal: CurrentPrincipal, state: State) -> BuildOut:
    async with state.database.tenant_session(principal.tenant_id) as session:
        return await builds.get_build(session, principal.tenant_id, build_id)


@router.get(
    "/{build_id}/events",
    response_class=StreamingResponse,
    responses={200: {"content": {EVENT_STREAM: {}}}},
)
async def build_events(
    build_id: UUID, principal: CurrentPrincipal, state: State
) -> StreamingResponse:
    """Server-sent events: every stored stage from the first, then ``done``.

    The client opens this before it posts the build, so the build row may not
    exist yet: wait for it (briefly) before answering, and 404 if it never
    appears in the caller's tenant.
    """
    if not await builds.wait_for_build(state.database, principal.tenant_id, build_id):
        raise NotFoundError("Build not found.")
    return StreamingResponse(
        builds.build_events(state.database, principal.tenant_id, build_id),
        media_type=EVENT_STREAM,
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
