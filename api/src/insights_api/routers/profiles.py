"""Profiles: build from a dataset, list, read, publish."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, status

from insights_api.auth.dependencies import AdminPrincipal, CurrentPrincipal
from insights_api.routers.deps import State
from insights_api.schemas import CreateProfileIn, ProfileDetailOut, ProfileList
from insights_api.services import profiles

router = APIRouter(prefix="/profiles", tags=["profiles"])


@router.get("")
async def list_profiles(principal: CurrentPrincipal, state: State) -> ProfileList:
    async with state.database.tenant_session(principal.tenant_id) as session:
        items = await profiles.list_profiles(session, principal.tenant_id)
    return ProfileList(items=items)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_profile(
    body: CreateProfileIn, principal: CurrentPrincipal, state: State
) -> ProfileDetailOut:
    return await profiles.build_and_store(
        state.database,
        principal,
        body.dataset_id,
        provider=state.narrative_provider,
        decision_model=state.decision_model,
        build_id=body.build_id,
        decision_daily_limit=state.settings.decision_daily_call_limit,
    )


@router.get("/{profile_id}")
async def get_profile(
    profile_id: UUID, principal: CurrentPrincipal, state: State
) -> ProfileDetailOut:
    async with state.database.tenant_session(principal.tenant_id) as session:
        return await profiles.get_profile_detail(session, principal, profile_id)


@router.post("/{profile_id}/publish")
async def publish_profile(
    profile_id: UUID, principal: AdminPrincipal, state: State
) -> ProfileDetailOut:
    async with state.database.tenant_session(principal.tenant_id) as session:
        return await profiles.publish(session, principal, profile_id)
