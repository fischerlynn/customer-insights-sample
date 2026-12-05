"""The caller's workspace: what it holds, emptying it, and restoring the demo data.

A reset deletes the tenant's builds, profiles (evidence and scored customers
cascade) and datasets (transactions cascade) in one tenant transaction. The
audit log is never touched (the runtime role cannot change it anyway), so the
reset itself is the next entry in an unbroken chain.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Select, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insights_api.auth import Principal
from insights_api.contracts import DecisionModel, NarrativeProvider
from insights_api.db import Database
from insights_api.errors import AppError, ConflictError, ForbiddenError, NotFoundError
from insights_api.models import Build, Dataset, Profile, Tenant, Transaction
from insights_api.schemas import (
    WorkspaceCountsOut,
    WorkspaceDeletedOut,
    WorkspaceOut,
    WorkspaceResetOut,
    WorkspaceRestoreOut,
)
from insights_api.seed import Pipeline, find_demo_tenant, load_demo_data
from insights_api.services import audit
from insights_api.services.decision_budget import decision_calls_today
from insights_api.services.tenants import get_tenant

RESET_ACTION = "workspace.reset"
RESTORED_ACTION = "workspace.restored"


class ConfirmationMismatchError(AppError):
    status = 422


@dataclass(frozen=True, slots=True)
class _Counts:
    datasets: int
    profiles: int
    builds: int

    @property
    def empty(self) -> bool:
        return self.datasets == 0 and self.profiles == 0 and self.builds == 0


async def _count(session: AsyncSession, query: Select[int]) -> int:
    return int(await session.scalar(query) or 0)


async def _counts(session: AsyncSession, tenant_id: UUID) -> _Counts:
    return _Counts(
        datasets=await _count(
            session, select(func.count()).select_from(Dataset).where(Dataset.tenant_id == tenant_id)
        ),
        profiles=await _count(
            session, select(func.count()).select_from(Profile).where(Profile.tenant_id == tenant_id)
        ),
        builds=await _count(
            session, select(func.count()).select_from(Build).where(Build.tenant_id == tenant_id)
        ),
    )


async def _tenant(session: AsyncSession, tenant_id: UUID) -> Tenant:
    tenant = await get_tenant(session, tenant_id)
    if tenant is None:
        raise ForbiddenError("Your organisation has no workspace here.")
    return tenant


def _is_demo(tenant: Tenant) -> bool:
    demo = find_demo_tenant(tenant.id)
    return demo is not None and demo.slug == tenant.slug


async def get_workspace(
    session: AsyncSession, tenant_id: UUID, *, decision_daily_limit: int
) -> WorkspaceOut:
    tenant = await _tenant(session, tenant_id)
    counts = await _counts(session, tenant_id)
    return WorkspaceOut(
        slug=tenant.slug,
        name=tenant.name,
        is_demo=_is_demo(tenant),
        counts=WorkspaceCountsOut(
            datasets=counts.datasets, profiles=counts.profiles, builds=counts.builds
        ),
        decision_calls_today=await decision_calls_today(session, tenant_id),
        decision_daily_limit=decision_daily_limit,
    )


async def _delete(
    session: AsyncSession, model: type[Build | Profile | Dataset], tenant_id: UUID
) -> int:
    result = await session.execute(
        delete(model).where(model.tenant_id == tenant_id).returning(model.id)
    )
    return len(result.all())


async def reset(database: Database, principal: Principal, confirm: str) -> WorkspaceResetOut:
    """Delete the tenant's working data in one transaction and audit the counts."""
    tenant_id = principal.tenant_id
    async with database.tenant_session(tenant_id) as session:
        tenant = await _tenant(session, tenant_id)
        if confirm != tenant.slug:
            raise ConfirmationMismatchError(
                "Type the workspace name exactly as shown to confirm the reset."
            )
        transactions = await _count(
            session,
            select(func.count()).select_from(Transaction).where(Transaction.tenant_id == tenant_id),
        )
        # Builds and profiles reference datasets, so they go first.
        builds = await _delete(session, Build, tenant_id)
        profiles = await _delete(session, Profile, tenant_id)
        datasets = await _delete(session, Dataset, tenant_id)
        deleted = WorkspaceDeletedOut(
            datasets=datasets, transactions=transactions, profiles=profiles, builds=builds
        )
        await audit.append(
            session,
            tenant_id=tenant_id,
            actor=principal.sub,
            action=RESET_ACTION,
            resource=f"tenant:{tenant_id}",
            detail={"deleted": deleted.model_dump()},
        )
    return WorkspaceResetOut(deleted=deleted)


async def restore_demo(
    database: Database,
    principal: Principal,
    *,
    provider: NarrativeProvider,
    decision_model: DecisionModel,
) -> WorkspaceRestoreOut:
    """Re-seed an empty demo workspace through the seed job's own code path."""
    tenant_id = principal.tenant_id
    async with database.tenant_session(tenant_id) as session:
        tenant = await _tenant(session, tenant_id)
        demo = find_demo_tenant(tenant_id)
        if demo is None or demo.slug != tenant.slug:
            raise NotFoundError("not a demo workspace")
        if not (await _counts(session, tenant_id)).empty:
            raise ConflictError("Reset the workspace before restoring the demo data.")

    pipeline = Pipeline(database=database, provider=provider, decision_model=decision_model)
    await load_demo_data(pipeline, (demo,))

    async with database.tenant_session(tenant_id) as session:
        counts = await _counts(session, tenant_id)
        restored = WorkspaceRestoreOut(datasets=counts.datasets, profiles=counts.profiles)
        await audit.append(
            session,
            tenant_id=tenant_id,
            actor=principal.sub,
            action=RESTORED_ACTION,
            resource=f"tenant:{tenant_id}",
            detail=restored.model_dump(),
        )
    return restored
