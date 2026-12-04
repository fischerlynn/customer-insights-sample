"""Scored customers of a profile."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Query

from insights_api.auth.dependencies import CurrentPrincipal
from insights_api.routers.deps import State
from insights_api.schemas import CustomerDetailOut, CustomerList
from insights_api.services import customers

router = APIRouter(prefix="/customers", tags=["customers"])


@router.get("")
async def list_customers(
    principal: CurrentPrincipal,
    state: State,
    profile_id: UUID | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    segment: customers.Segment = "all",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CustomerList:
    async with state.database.tenant_session(principal.tenant_id) as session:
        return await customers.list_customers(
            session,
            principal.tenant_id,
            profile_id=profile_id,
            q=q,
            segment=segment,
            limit=limit,
            offset=offset,
        )


@router.get("/{customer_ref}")
async def get_customer(
    customer_ref: Annotated[str, Path(max_length=200)],
    principal: CurrentPrincipal,
    state: State,
    profile_id: UUID | None = None,
) -> CustomerDetailOut:
    async with state.database.tenant_session(principal.tenant_id) as session:
        return await customers.get_customer(session, principal, customer_ref, profile_id=profile_id)
