"""Tenants. The runtime role can only read them; they are created with the owner connection."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from insights_api.models import Tenant


async def get_tenant(session: AsyncSession, tenant_id: UUID) -> Tenant | None:
    tenant: Tenant | None = await session.scalar(select(Tenant).where(Tenant.id == tenant_id))
    return tenant


async def ensure_tenant(session: AsyncSession, *, tenant_id: UUID, slug: str, name: str) -> None:
    """Create the tenant if missing; ``session`` must have ``app.tenant_id`` set to it."""
    await session.execute(
        insert(Tenant)
        .values(id=tenant_id, slug=slug, name=name)
        .on_conflict_do_nothing(index_elements=[Tenant.id])
    )
