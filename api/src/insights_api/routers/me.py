"""Who am I, and which workspace am I in?"""

from __future__ import annotations

from fastapi import APIRouter

from insights_api.auth.dependencies import CurrentPrincipal
from insights_api.errors import ForbiddenError
from insights_api.routers.deps import State
from insights_api.schemas import MeOut, TenantOut
from insights_api.services.tenants import get_tenant

router = APIRouter(tags=["identity"])


@router.get("/me")
async def me(principal: CurrentPrincipal, state: State) -> MeOut:
    async with state.database.tenant_session(principal.tenant_id) as session:
        tenant = await get_tenant(session, principal.tenant_id)
    if tenant is None:
        raise ForbiddenError("Your organisation has no workspace here.")
    return MeOut(
        sub=principal.sub,
        name=principal.name,
        email=principal.email,
        roles=sorted(principal.roles),
        tenant=TenantOut(id=tenant.id, name=tenant.name, slug=tenant.slug),
        build=state.settings.build_commit,
    )
