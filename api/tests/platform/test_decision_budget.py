"""The daily decision-call allowance is counted from today's ``profile.built`` audit entries."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from support import DatabaseUrls

from insights_api.db import Database
from insights_api.seed import DemoTenant, create_tenants
from insights_api.services import audit
from insights_api.services.decision_budget import (
    decision_calls_today,
    remaining_allowance,
    remaining_from,
    utc_day_bounds,
)

# Its own tenant, so other tests' audit entries never reach these sums.
BUDGET_TENANT = DemoTenant(
    id=UUID("44444444-4444-4444-8444-444444444444"),
    slug="budget",
    name="Budget Demo Test",
    dataset_name="unused",
    publish=False,
)


@pytest.fixture(scope="module")
async def budget_database(migrated: DatabaseUrls) -> AsyncIterator[Database]:
    owner = Database.connect(migrated.owner, pooled=False)
    try:
        await create_tenants(owner, (BUDGET_TENANT,))
    finally:
        await owner.dispose()
    database = Database.connect(migrated.runtime, pool_size=1)
    try:
        async with database.tenant_session(BUDGET_TENANT.id) as session:
            for action, detail in (
                ("profile.built", {"decision_calls": 3}),
                ("profile.built", {"decision_calls": 4}),
                ("profile.built", {"status": "validated"}),
                ("profile.published", {"decision_calls": 50}),
            ):
                await audit.append(
                    session,
                    tenant_id=BUDGET_TENANT.id,
                    actor="budget-test",
                    action=action,
                    resource="profile:probe",
                    detail=detail,
                )
        yield database
    finally:
        await database.dispose()


async def test_counts_only_todays_profile_built_entries(budget_database: Database) -> None:
    async with budget_database.tenant_session(BUDGET_TENANT.id) as session:
        assert await decision_calls_today(session, BUDGET_TENANT.id) == 7
        tomorrow = datetime.now(UTC) + timedelta(days=1)
        assert await decision_calls_today(session, BUDGET_TENANT.id, now=tomorrow) == 0


async def test_remaining_allowance(budget_database: Database) -> None:
    async with budget_database.tenant_session(BUDGET_TENANT.id) as session:
        assert await remaining_allowance(session, BUDGET_TENANT.id, limit=10) == 3
        assert await remaining_allowance(session, BUDGET_TENANT.id, limit=5) == 0
        assert await remaining_allowance(session, BUDGET_TENANT.id, limit=0) is None


async def test_other_tenants_see_none_of_it(budget_database: Database) -> None:
    other = UUID("11111111-1111-4111-8111-111111111111")
    async with budget_database.tenant_session(other) as session:
        assert await decision_calls_today(session, BUDGET_TENANT.id) == 0


def test_remaining_from_and_day_bounds() -> None:
    assert remaining_from(0, 200) == 200
    assert remaining_from(250, 200) == 0
    assert remaining_from(5, 0) is None
    late = datetime(2026, 3, 1, 23, 30, tzinfo=UTC)
    start, end = utc_day_bounds(late.astimezone(UTC) + timedelta(hours=1))
    assert start == datetime(2026, 3, 2, tzinfo=UTC)
    assert end == datetime(2026, 3, 3, tzinfo=UTC)
