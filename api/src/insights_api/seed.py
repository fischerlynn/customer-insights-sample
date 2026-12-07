"""Seed the two demo tenants: ``python -m insights_api.seed``.

Idempotent: every step checks for its result first, so it is safe on every
start. Tenants are created with the owner connection (``MIGRATION_DATABASE_URL``)
because the runtime role may only read them. Everything else goes through the
same services as the API, with the runtime connection, so seeded datasets
pass the real privacy gate and pipeline and appear in the audit trail.

- Orchard: one rejected dataset, one accepted dataset, one profile, published.
- Harbor: one rejected dataset, one accepted dataset, one profile left validated.

Each tenant's rejected dataset is a file with identifiers that the privacy gate
refuses, so the demo guide's privacy-gate step holds whichever tenant a visitor
signs in to.

The two halves can run separately (``--step tenants``, ``--step data``). That
is for deployments where each database role is a different managed identity
and one process can sign in as only one of them: the migration job creates the
tenants, and a job running as the API's identity loads the data.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

import httpx

from insights_api.auth import ADMIN, Principal
from insights_api.config import SeedSettings
from insights_api.contracts import DecisionModel, NarrativeProvider
from insights_api.db import Database
from insights_api.decisions import make_decision_model
from insights_api.logging import configure_logging, get_logger
from insights_api.narrative import make_provider
from insights_api.services import datasets, profiles
from insights_api.services.tenants import ensure_tenant
from insights_api.synth import csv_with_identifiers, generate_transactions, to_csv

_log = get_logger("insights_api.seed")

SEED_ACTOR = "seed"

Step = Literal["all", "tenants", "data"]


@dataclass(frozen=True, slots=True)
class DemoTenant:
    id: UUID
    slug: str
    name: str
    dataset_name: str
    publish: bool
    rejected_dataset_name: str | None = None


ORCHARD = DemoTenant(
    id=UUID("11111111-1111-4111-8111-111111111111"),
    slug="orchard",
    name="Orchard Demo Retail",
    dataset_name="Orchard purchase history",
    publish=True,
    rejected_dataset_name="Orchard export with identifiers",
)
HARBOR = DemoTenant(
    id=UUID("22222222-2222-4222-8222-222222222222"),
    slug="harbor",
    name="Harbor Demo Travel",
    dataset_name="Harbor booking history",
    publish=False,
    rejected_dataset_name="Harbor export with identifiers",
)
DEMO_TENANTS = (ORCHARD, HARBOR)


def find_demo_tenant(tenant_id: UUID) -> DemoTenant | None:
    """The seeded demo tenant with this id, or ``None`` for any other tenant."""
    return next((tenant for tenant in DEMO_TENANTS if tenant.id == tenant_id), None)


@dataclass(frozen=True, slots=True)
class Pipeline:
    database: Database
    provider: NarrativeProvider
    decision_model: DecisionModel
    # The daily allowance of decision-model calls (0 = unlimited). The operator's
    # seed job leaves it at 0; the API's restore-demo passes the configured limit.
    decision_daily_limit: int = 0


async def create_tenants(owner: Database, tenants: tuple[DemoTenant, ...]) -> None:
    for tenant in tenants:
        async with owner.tenant_session(tenant.id) as session:
            await ensure_tenant(session, tenant_id=tenant.id, slug=tenant.slug, name=tenant.name)


async def _ensure_dataset(
    pipeline: Pipeline, principal: Principal, name: str, csv: bytes
) -> tuple[UUID, str]:
    async with pipeline.database.tenant_session(principal.tenant_id) as session:
        existing = await datasets.find_dataset_by_name(session, principal.tenant_id, name)
    if existing is not None:
        return existing.id, existing.status
    created = await datasets.upload_dataset(pipeline.database, principal, name=name, data=csv)
    _log.info("seed_dataset_uploaded", tenant=principal.tenant_id, status=created.status)
    return created.id, created.status


async def seed_tenant(pipeline: Pipeline, tenant: DemoTenant) -> None:
    """Load one demo tenant's datasets and profile. The seed job runs this for each tenant;
    the API's restore-demo runs it for the caller's tenant alone."""
    principal = Principal(
        sub=SEED_ACTOR,
        name="Seed script",
        email=None,
        tenant_id=tenant.id,
        roles=frozenset({ADMIN}),
    )
    if tenant.rejected_dataset_name is not None:
        _, status = await _ensure_dataset(
            pipeline, principal, tenant.rejected_dataset_name, csv_with_identifiers(tenant.slug)
        )
        if status != "rejected":
            raise RuntimeError(f"{tenant.slug}: the identifier file was not rejected")

    csv = to_csv(generate_transactions(tenant.slug))
    dataset_id, status = await _ensure_dataset(pipeline, principal, tenant.dataset_name, csv)
    if status != "accepted":
        raise RuntimeError(f"{tenant.slug}: the demo dataset was rejected by the privacy gate")

    async with pipeline.database.tenant_session(tenant.id) as session:
        profile_id = await profiles.latest_profile_id_for_dataset(session, tenant.id, dataset_id)
    if profile_id is None:
        detail = await profiles.build_and_store(
            pipeline.database,
            principal,
            dataset_id,
            provider=pipeline.provider,
            decision_model=pipeline.decision_model,
            decision_daily_limit=pipeline.decision_daily_limit,
        )
        profile_id, status = detail.id, detail.status
        _log.info(
            "seed_profile_built",
            tenant=tenant.slug,
            status=status,
            promising_method=detail.promising_method,
        )
    else:
        async with pipeline.database.tenant_session(tenant.id) as session:
            profile, _ = await profiles.get_profile_row(session, tenant.id, profile_id)
            status = profile.status

    if status == "failed_validation":
        raise RuntimeError(f"{tenant.slug}: the demo profile failed its holdout check")
    if tenant.publish and status == "validated":
        async with pipeline.database.tenant_session(tenant.id) as session:
            await profiles.publish(session, principal, profile_id)
        _log.info("seed_profile_published", tenant=tenant.slug)


async def load_demo_data(pipeline: Pipeline, tenants: tuple[DemoTenant, ...]) -> None:
    for tenant in tenants:
        await seed_tenant(pipeline, tenant)


async def seed_tenants(settings: SeedSettings) -> None:
    """Create the demo tenants. Needs the owner connection."""
    if not settings.migration_database_url:
        raise RuntimeError("MIGRATION_DATABASE_URL is required to create tenants.")
    owner = Database.connect(
        settings.migration_database_url, auth_mode=settings.db_auth_mode, pooled=False
    )
    try:
        await create_tenants(owner, DEMO_TENANTS)
    finally:
        await owner.dispose()


async def seed_data(settings: SeedSettings) -> None:
    """Load datasets and profiles through the real pipeline. Needs the runtime connection."""
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL is required to load the demo data.")
    runtime = Database.connect(settings.database_url, auth_mode=settings.db_auth_mode, pooled=False)
    try:
        async with httpx.AsyncClient(timeout=settings.provider_timeout_seconds) as http:
            jev_key, anthropic_key = settings.jev_api_key, settings.anthropic_api_key
            pipeline = Pipeline(
                database=runtime,
                provider=make_provider(
                    settings.narrative_provider,
                    anthropic_api_key=anthropic_key.get_secret_value() if anthropic_key else None,
                    anthropic_model=settings.anthropic_model,
                    http_client=http,
                ),
                decision_model=make_decision_model(
                    settings.decision_provider,
                    jev_api_key=jev_key.get_secret_value() if jev_key else None,
                    jev_base_url=settings.jev_base_url,
                    jev_model=settings.jev_model,
                    http_client=http,
                ),
            )
            await load_demo_data(pipeline, DEMO_TENANTS)
    finally:
        await runtime.dispose()


async def seed(settings: SeedSettings, step: Step = "all") -> None:
    if step in ("all", "tenants"):
        await seed_tenants(settings)
    if step in ("all", "data"):
        await seed_data(settings)


def parse_step(argv: list[str] | None = None) -> Step:
    parser = argparse.ArgumentParser(
        prog="python -m insights_api.seed", description="Seed the two demo tenants."
    )
    parser.add_argument(
        "--step",
        choices=("all", "tenants", "data"),
        default="all",
        help="all (default): tenants, then data. tenants: create the tenants with the owner "
        "connection. data: load datasets and profiles with the runtime connection.",
    )
    step: Step = parser.parse_args(argv).step
    return step


def main(argv: list[str] | None = None) -> int:
    step = parse_step(argv)
    settings = SeedSettings()
    configure_logging(settings.log_level, settings.log_format)
    try:
        asyncio.run(seed(settings, step))
    except Exception:
        _log.exception("seed_failed", step=step)
        return 1
    _log.info("seed_complete", step=step)
    return 0


if __name__ == "__main__":
    sys.exit(main())
