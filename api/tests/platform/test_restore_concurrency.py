"""A restore of the demo data never removes or races what others do in the workspace.

If a restore fails part-way it removes what it loaded itself and nothing that
another admin added while it ran. Only one restore runs per workspace at a time:
a second one is refused with 409 and a plain message instead of loading the
demo data twice.

Each test uses its own tenant, registered as a demo tenant for the test, and a
fake decision model of Jev's tier (no network).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select
from support import DatabaseUrls, JwksServer, TokenFactory, assert_problem
from test_restore_allowance import (
    RESET,
    RESTORE,
    FakeJev,
    audit_details,
    headers,
    limited_app,
    row_counts,
)

from insights_api import seed
from insights_api.auth import Principal
from insights_api.db import Database
from insights_api.models import Dataset, Transaction
from insights_api.seed import DemoTenant, create_tenants
from insights_api.services import datasets, profiles
from insights_api.services import workspace as workspace_service
from insights_api.synth import generate_transactions, to_csv

LIMIT = 1000


def _tenant(n: int, slug: str) -> DemoTenant:
    return DemoTenant(
        id=UUID(f"88888888-8888-4888-8888-{n:012d}"),
        slug=f"concurrent-{slug}",
        name=f"Concurrent {slug.title()} Test",
        dataset_name="Concurrent test purchase history",
        publish=True,
    )


KEEPS_OTHERS = _tenant(1, "keeps")
ONE_AT_A_TIME = _tenant(2, "single")
TENANTS = (KEEPS_OTHERS, ONE_AT_A_TIME)


@pytest.fixture(scope="module")
async def concurrent_tenants(migrated: DatabaseUrls) -> DatabaseUrls:
    owner = Database.connect(migrated.owner, pooled=False)
    try:
        await create_tenants(owner, TENANTS)
    finally:
        await owner.dispose()
    return migrated


@pytest.fixture(autouse=True)
def demo_tenants(monkeypatch: pytest.MonkeyPatch) -> None:
    by_id = {tenant.id: tenant for tenant in TENANTS}
    real_find, real_generate = seed.find_demo_tenant, seed.generate_transactions

    def find(tenant_id: UUID) -> DemoTenant | None:
        return by_id.get(tenant_id) or real_find(tenant_id)

    def generate(tenant: str) -> Any:
        return real_generate("orchard" if tenant.startswith("concurrent-") else tenant)

    monkeypatch.setattr(workspace_service, "find_demo_tenant", find)
    monkeypatch.setattr(seed, "generate_transactions", generate)


@pytest.fixture
async def database(concurrent_tenants: DatabaseUrls) -> AsyncIterator[Database]:
    db = Database.connect(concurrent_tenants.runtime, pool_size=1)
    try:
        yield db
    finally:
        await db.dispose()


def other_admin(tenant: DemoTenant) -> Principal:
    return Principal(
        sub=f"{tenant.slug}-other-admin",
        name="Other admin",
        email=None,
        tenant_id=tenant.id,
        roles=frozenset({"admin"}),
    )


async def dataset_names(database: Database, tenant: DemoTenant) -> list[tuple[str, str]]:
    async with database.tenant_session(tenant.id) as session:
        rows = await session.execute(
            select(Dataset.name, Dataset.uploaded_by)
            .where(Dataset.tenant_id == tenant.id)
            .order_by(Dataset.name)
        )
        return [(name, by) for name, by in rows.all()]


async def test_a_failed_restore_keeps_what_another_admin_added_meanwhile(
    concurrent_tenants: DatabaseUrls,
    jwks_server: JwksServer,
    tokens: TokenFactory,
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant, other = KEEPS_OTHERS, other_admin(KEEPS_OTHERS)
    real_load = workspace_service.load_demo_data

    async def load_while_another_admin_uploads(pipeline: Any, tenants: Any) -> None:
        # Another admin uploads a file after the restore began, then the restore fails.
        await datasets.upload_dataset(
            database,
            other,
            name="Added during the restore",
            data=to_csv(generate_transactions("harbor")),
        )
        await real_load(pipeline, tenants)

    def broken(**_: Any) -> Any:
        raise RuntimeError("storage failed")

    monkeypatch.setattr(workspace_service, "load_demo_data", load_while_another_admin_uploads)
    monkeypatch.setattr(profiles, "_profile_row", broken)

    model = FakeJev()
    async with limited_app(concurrent_tenants, jwks_server, model, LIMIT) as client:
        response = await client.post(RESTORE, headers=headers(tokens, tenant))
        assert response.status_code == 500

    assert await dataset_names(database, tenant) == [("Added during the restore", other.sub)]
    counts = await row_counts(database, tenant)
    assert counts["profiles"] == 0 and counts["builds"] == 0, counts
    async with database.tenant_session(tenant.id) as session:
        kept = await session.scalar(select(Dataset.id).where(Dataset.tenant_id == tenant.id))
        rows = await session.scalars(
            select(Transaction.dataset_id).where(Transaction.tenant_id == tenant.id)
        )
        assert set(rows) == {kept}
    [rolled_back] = await audit_details(database, tenant, "workspace.restore_rolled_back")
    assert rolled_back["deleted"]["datasets"] == 1
    assert rolled_back["deleted"]["profiles"] == 0
    assert await audit_details(database, tenant, "workspace.restored") == []


async def test_a_second_restore_at_the_same_time_is_refused(
    concurrent_tenants: DatabaseUrls,
    jwks_server: JwksServer,
    tokens: TokenFactory,
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant = ONE_AT_A_TIME
    real_load = workspace_service.load_demo_data
    started, release = asyncio.Event(), asyncio.Event()

    async def held_open(pipeline: Any, tenants: Any) -> None:
        started.set()
        await release.wait()
        await real_load(pipeline, tenants)

    monkeypatch.setattr(workspace_service, "load_demo_data", held_open)

    model = FakeJev()
    async with limited_app(concurrent_tenants, jwks_server, model, LIMIT) as client:
        first = asyncio.create_task(client.post(RESTORE, headers=headers(tokens, tenant)))
        await asyncio.wait_for(started.wait(), timeout=30)

        second = await client.post(RESTORE, headers=headers(tokens, tenant))
        body = assert_problem(second, 409)
        assert body["detail"] == (
            "The demo data is already being restored in this workspace. "
            "Wait for that restore to finish."
        )

        release.set()
        response = await asyncio.wait_for(first, timeout=120)
        assert response.status_code == 200, response.text
        assert response.json() == {"datasets": 1, "profiles": 1}
        assert len(await audit_details(database, tenant, "workspace.restored")) == 1

        # The lock ends with the restore: after a reset the next restore runs.
        reset = await client.post(
            RESET, headers=headers(tokens, tenant), json={"confirm": tenant.slug}
        )
        assert reset.status_code == 200, reset.text
        again = await client.post(RESTORE, headers=headers(tokens, tenant))
        assert again.status_code == 200, again.text
    assert len(await audit_details(database, tenant, "workspace.restored")) == 2
