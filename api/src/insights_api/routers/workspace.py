"""The caller's workspace: what it holds, emptying it, and restoring the demo data."""

from __future__ import annotations

from fastapi import APIRouter

from insights_api.auth.dependencies import AdminPrincipal, CurrentPrincipal
from insights_api.routers.deps import State
from insights_api.schemas import (
    WorkspaceOut,
    WorkspaceResetIn,
    WorkspaceResetOut,
    WorkspaceRestoreOut,
)
from insights_api.services import workspace

router = APIRouter(prefix="/workspace", tags=["workspace"])


@router.get("")
async def get_workspace(principal: CurrentPrincipal, state: State) -> WorkspaceOut:
    async with state.database.tenant_session(principal.tenant_id) as session:
        return await workspace.get_workspace(
            session,
            principal.tenant_id,
            decision_daily_limit=state.settings.decision_daily_call_limit,
            decision_model=state.decision_model,
        )


@router.post("/reset")
async def reset_workspace(
    body: WorkspaceResetIn, principal: AdminPrincipal, state: State
) -> WorkspaceResetOut:
    return await workspace.reset(state.database, principal, body.confirm)


@router.post("/restore-demo")
async def restore_demo(principal: AdminPrincipal, state: State) -> WorkspaceRestoreOut:
    return await workspace.restore_demo(
        state.database,
        principal,
        provider=state.narrative_provider,
        decision_model=state.decision_model,
        decision_daily_limit=state.settings.decision_daily_call_limit,
    )
