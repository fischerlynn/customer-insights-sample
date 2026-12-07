"""The caller's workspace: what it holds, emptying it, and restoring the demo data.

A reset deletes the tenant's builds, profiles (evidence and scored customers
cascade) and datasets (transactions cascade) in one tenant transaction. The
audit log is never touched (the runtime role cannot change it anyway), so the
reset itself is the next entry in an unbroken chain.

Restoring the demo data builds a profile, so it spends decision-model calls
like any build. Before loading anything it checks that its worst case fits
today's allowance (``services.decision_budget``) and refuses with 429
otherwise. If loading fails part-way, what that restore loaded (rows written
by the seed actor that were not there when it began) is removed again; anything
another admin added meanwhile is kept. Only one restore runs per workspace at a
time: a transaction-scoped advisory lock is held for the whole restore, and a
second request is refused with 409 instead of waiting.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

import anyio
from sqlalchemy import Select, delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from insights_api.auth import Principal
from insights_api.contracts import DecisionModel, NarrativeProvider, Tier
from insights_api.db import Database
from insights_api.errors import AppError, ConflictError, ForbiddenError, NotFoundError
from insights_api.models import Build, Dataset, Profile, Tenant, Transaction
from insights_api.narrative.validator import MAX_CLAIMS
from insights_api.schemas import (
    WorkspaceCountsOut,
    WorkspaceDeletedOut,
    WorkspaceOut,
    WorkspaceResetOut,
    WorkspaceRestoreOut,
)
from insights_api.seed import SEED_ACTOR, Pipeline, find_demo_tenant, load_demo_data
from insights_api.services import audit, decision_budget
from insights_api.services.builds import short_error
from insights_api.services.decision_budget import decision_calls_today
from insights_api.services.tenants import get_tenant

RESET_ACTION = "workspace.reset"
RESTORED_ACTION = "workspace.restored"
RESTORE_REFUSED_ACTION = "workspace.restore_refused"
RESTORE_ROLLED_BACK_ACTION = "workspace.restore_rolled_back"

# A restore builds one profile for the caller's demo tenant (seed.seed_tenant).
RESTORE_BUILDS = 1

# Its own key space, so it never collides with the audit chain's per-tenant lock.
_TRY_LOCK_RESTORE = text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))")


class RestoreInProgressError(ConflictError):
    pass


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


def restore_worst_case_calls(decision_model: DecisionModel) -> int:
    """The most decision-model calls a restore could spend; none for a non-decision model."""
    return RESTORE_BUILDS * MAX_CLAIMS if decision_model.tier is Tier.DECISION else 0


async def get_workspace(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    decision_daily_limit: int,
    decision_model: DecisionModel,
) -> WorkspaceOut:
    tenant = await _tenant(session, tenant_id)
    counts = await _counts(session, tenant_id)
    restore_check = await decision_budget.check_allowance(
        session,
        tenant_id,
        needed=restore_worst_case_calls(decision_model),
        limit=decision_daily_limit,
        subject="restore",
    )
    return WorkspaceOut(
        slug=tenant.slug,
        name=tenant.name,
        is_demo=_is_demo(tenant),
        counts=WorkspaceCountsOut(
            datasets=counts.datasets, profiles=counts.profiles, builds=counts.builds
        ),
        decision_calls_today=await decision_calls_today(session, tenant_id),
        decision_daily_limit=decision_daily_limit,
        restore_affordable=restore_check.allowed,
    )


async def _delete(
    session: AsyncSession, model: type[Build | Profile | Dataset], tenant_id: UUID
) -> int:
    result = await session.execute(
        delete(model).where(model.tenant_id == tenant_id).returning(model.id)
    )
    return len(result.all())


async def _delete_all(session: AsyncSession, tenant_id: UUID) -> WorkspaceDeletedOut:
    transactions = await _count(
        session,
        select(func.count()).select_from(Transaction).where(Transaction.tenant_id == tenant_id),
    )
    # Builds and profiles reference datasets, so they go first.
    builds = await _delete(session, Build, tenant_id)
    profiles = await _delete(session, Profile, tenant_id)
    datasets = await _delete(session, Dataset, tenant_id)
    return WorkspaceDeletedOut(
        datasets=datasets, transactions=transactions, profiles=profiles, builds=builds
    )


async def reset(database: Database, principal: Principal, confirm: str) -> WorkspaceResetOut:
    """Delete the tenant's working data in one transaction and audit the counts."""
    tenant_id = principal.tenant_id
    async with database.tenant_session(tenant_id) as session:
        tenant = await _tenant(session, tenant_id)
        if confirm != tenant.slug:
            raise ConfirmationMismatchError(
                "Type the workspace name exactly as shown to confirm the reset."
            )
        deleted = await _delete_all(session, tenant_id)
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
    decision_daily_limit: int,
) -> WorkspaceRestoreOut:
    """Re-seed an empty demo workspace through the seed job's own code path.

    Refused (429, audited) before anything is loaded when the restore's worst
    case does not fit today's decision-model allowance.
    """
    tenant_id = principal.tenant_id
    # The lock lives as long as this transaction, which only holds it.
    async with database.tenant_session(tenant_id) as lock_session:
        if not await lock_session.scalar(
            _TRY_LOCK_RESTORE, {"key": f"workspace-restore:{tenant_id}"}
        ):
            raise RestoreInProgressError(
                "The demo data is already being restored in this workspace. "
                "Wait for that restore to finish."
            )
        return await _restore_locked(
            database,
            principal,
            provider=provider,
            decision_model=decision_model,
            decision_daily_limit=decision_daily_limit,
        )


async def _restore_locked(
    database: Database,
    principal: Principal,
    *,
    provider: NarrativeProvider,
    decision_model: DecisionModel,
    decision_daily_limit: int,
) -> WorkspaceRestoreOut:
    tenant_id = principal.tenant_id
    async with database.tenant_session(tenant_id) as session:
        tenant = await _tenant(session, tenant_id)
        demo = find_demo_tenant(tenant_id)
        if demo is None or demo.slug != tenant.slug:
            raise NotFoundError("not a demo workspace")
        if not (await _counts(session, tenant_id)).empty:
            raise ConflictError("Reset the workspace before restoring the demo data.")
        check = await decision_budget.check_allowance(
            session,
            tenant_id,
            needed=restore_worst_case_calls(decision_model),
            limit=decision_daily_limit,
            subject="restore",
        )
        if not check.allowed:
            await audit.append(
                session,
                tenant_id=tenant_id,
                actor=principal.sub,
                action=RESTORE_REFUSED_ACTION,
                resource=f"tenant:{tenant_id}",
                detail=check.detail(),
            )
        before = await _seed_rows(session, tenant_id)
    # Raised outside the transaction, so the refusal's audit entry is kept.
    if not check.allowed:
        raise check.refusal()

    pipeline = Pipeline(
        database=database,
        provider=provider,
        decision_model=decision_model,
        decision_daily_limit=decision_daily_limit,
    )
    try:
        await load_demo_data(pipeline, (demo,))
    except BaseException as exc:
        with anyio.CancelScope(shield=True):
            await _roll_back_restore(database, principal, before, exc)
        raise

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


@dataclass(frozen=True, slots=True)
class _SeedRows:
    datasets: frozenset[UUID]
    profiles: frozenset[UUID]
    builds: frozenset[UUID]


async def _ids(session: AsyncSession, query: Select[UUID]) -> frozenset[UUID]:
    return frozenset(await session.scalars(query))


async def _seed_rows(session: AsyncSession, tenant_id: UUID) -> _SeedRows:
    """The tenant's rows written by the seed actor, which is who a restore loads as."""
    return _SeedRows(
        datasets=await _ids(
            session,
            select(Dataset.id).where(
                Dataset.tenant_id == tenant_id, Dataset.uploaded_by == SEED_ACTOR
            ),
        ),
        profiles=await _ids(
            session,
            select(Profile.id).where(
                Profile.tenant_id == tenant_id, Profile.created_by == SEED_ACTOR
            ),
        ),
        builds=await _ids(
            session,
            select(Build.id).where(Build.tenant_id == tenant_id, Build.started_by == SEED_ACTOR),
        ),
    )


async def _delete_restored(
    session: AsyncSession, tenant_id: UUID, before: _SeedRows
) -> WorkspaceDeletedOut:
    """Delete the seed rows that appeared since ``before``; nobody else's rows.

    A loaded dataset that another admin has meanwhile built from is kept, since
    their profile or build still refers to it.
    """
    now = await _seed_rows(session, tenant_id)
    builds = now.builds - before.builds
    profiles = now.profiles - before.profiles
    datasets = now.datasets - before.datasets
    if builds:
        await session.execute(
            delete(Build).where(Build.tenant_id == tenant_id, Build.id.in_(builds))
        )
    if profiles:
        await session.execute(
            delete(Profile).where(Profile.tenant_id == tenant_id, Profile.id.in_(profiles))
        )
    used_by_profiles = select(Profile.dataset_id).where(Profile.tenant_id == tenant_id)
    used_by_builds = select(Build.dataset_id).where(Build.tenant_id == tenant_id)
    datasets -= await _ids(session, used_by_profiles) | await _ids(session, used_by_builds)
    transactions = 0
    if datasets:
        rows = select(func.count()).select_from(Transaction)
        transactions = await _count(
            session,
            rows.where(Transaction.tenant_id == tenant_id, Transaction.dataset_id.in_(datasets)),
        )
        await session.execute(
            delete(Dataset).where(Dataset.tenant_id == tenant_id, Dataset.id.in_(datasets))
        )
    return WorkspaceDeletedOut(
        datasets=len(datasets),
        transactions=transactions,
        profiles=len(profiles),
        builds=len(builds),
    )


async def _roll_back_restore(
    database: Database, principal: Principal, before: _SeedRows, exc: BaseException
) -> None:
    """Remove what a failed restore loaded and nothing else. Never raises."""
    tenant_id = principal.tenant_id
    try:
        async with database.tenant_session(tenant_id) as session:
            deleted = await _delete_restored(session, tenant_id, before)
            await audit.append(
                session,
                tenant_id=tenant_id,
                actor=principal.sub,
                action=RESTORE_ROLLED_BACK_ACTION,
                resource=f"tenant:{tenant_id}",
                detail={"deleted": deleted.model_dump(), "error": short_error(exc)},
            )
    except Exception:  # noqa: S110 - the original error is the one worth raising
        pass
