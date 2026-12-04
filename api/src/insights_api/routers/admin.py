"""Administration: the tenant's audit trail and its integrity check."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from insights_api.auth import ADMIN
from insights_api.auth.dependencies import AdminPrincipal, require_role
from insights_api.routers.deps import State
from insights_api.schemas import AuditEntryOut, AuditList, AuditVerification
from insights_api.services import audit

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_role(ADMIN))])


@router.get("/audit")
async def list_audit(
    principal: AdminPrincipal,
    state: State,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AuditList:
    async with state.database.tenant_session(principal.tenant_id) as session:
        entries, total = await audit.list_entries(
            session, principal.tenant_id, limit=limit, offset=offset
        )
        items = [
            AuditEntryOut(
                seq=e.seq,
                at=e.at,
                actor=e.actor,
                action=e.action,
                resource=e.resource,
                detail=e.detail,
                prev_hash=e.prev_hash,
                hash=e.hash,
            )
            for e in entries
        ]
    return AuditList(items=items, total=total)


@router.get("/audit/verify")
async def verify_audit(principal: AdminPrincipal, state: State) -> AuditVerification:
    async with state.database.tenant_session(principal.tenant_id) as session:
        result = await audit.verify_chain(session, principal.tenant_id)
    return AuditVerification(
        valid=result.valid, entries=result.entries, first_invalid_seq=result.first_invalid_seq
    )
