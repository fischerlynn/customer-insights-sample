"""Both demo tenants are seeded with a rejected identifiers file, idempotently.

The demo guide's privacy-gate step shows a rejected upload in whichever tenant
the visitor signed in to, so Orchard needs one as Harbor has. The seed runs on
every start, so a second run on a seeded database must add nothing.

The run uses its own tenant with Orchard's recipe, so the shared Orchard data
of other tests is left alone.
"""

from __future__ import annotations

import dataclasses
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select
from support import DatabaseUrls, ScriptedProvider

from insights_api import seed
from insights_api.db import Database
from insights_api.decisions import make_decision_model
from insights_api.models import Dataset, Profile
from insights_api.seed import HARBOR, ORCHARD, Pipeline, create_tenants

SEEDED = dataclasses.replace(
    ORCHARD,
    id=UUID("77777777-7777-4777-8777-000000000001"),
    slug="seed-twice",
    name="Seed Twice Test",
)


def test_both_demo_tenants_have_a_rejected_identifiers_file() -> None:
    assert ORCHARD.rejected_dataset_name is not None
    assert HARBOR.rejected_dataset_name is not None
    assert ORCHARD.rejected_dataset_name != ORCHARD.dataset_name


@pytest.fixture
def orchard_recipe(monkeypatch: pytest.MonkeyPatch) -> None:
    """The test tenant's files follow Orchard's recipe."""
    real_generate, real_identifiers = seed.generate_transactions, seed.csv_with_identifiers

    def generate(tenant: str) -> Any:
        return real_generate("orchard" if tenant == SEEDED.slug else tenant)

    def identifiers(tenant: str = "harbor") -> bytes:
        return real_identifiers("orchard" if tenant == SEEDED.slug else tenant)

    monkeypatch.setattr(seed, "generate_transactions", generate)
    monkeypatch.setattr(seed, "csv_with_identifiers", identifiers)


@pytest.fixture
async def database(migrated: DatabaseUrls) -> AsyncIterator[Database]:
    owner = Database.connect(migrated.owner, pooled=False)
    try:
        await create_tenants(owner, (SEEDED,))
    finally:
        await owner.dispose()
    db = Database.connect(migrated.runtime, pool_size=1)
    try:
        yield db
    finally:
        await db.dispose()


async def _state(database: Database) -> tuple[dict[str, str], list[str]]:
    async with database.tenant_session(SEEDED.id) as session:
        datasets = (
            await session.execute(
                select(Dataset.name, Dataset.status).where(Dataset.tenant_id == SEEDED.id)
            )
        ).all()
        statuses = (
            await session.execute(select(Profile.status).where(Profile.tenant_id == SEEDED.id))
        ).scalars()
        return {name: status for name, status in datasets}, list(statuses)


async def test_seeding_twice_leaves_one_rejected_and_one_published_profile(
    database: Database, orchard_recipe: None
) -> None:
    pipeline = Pipeline(
        database=database,
        provider=ScriptedProvider(),
        decision_model=make_decision_model("deterministic"),
    )
    expected = {SEEDED.dataset_name: "accepted", SEEDED.rejected_dataset_name: "rejected"}

    await seed.seed_tenant(pipeline, SEEDED)
    assert await _state(database) == (expected, ["published"])

    await seed.seed_tenant(pipeline, SEEDED)
    assert await _state(database) == (expected, ["published"])
