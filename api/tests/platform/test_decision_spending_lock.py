"""Builds started at the same time cannot together spend beyond the daily allowance.

A build checks the allowance before its first decision-model call and audits
its calls when it ends. Two builds of one tenant therefore spend one after the
other: the second checks only once the first's calls are counted, and is
refused when its worst case no longer fits.

A fake decision model of Jev's tier, slowed down so both builds would
otherwise check before either is counted, stands in for the hosted one.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Coroutine, Sequence
from typing import Any
from uuid import UUID

import httpx
import pytest
from support import DatabaseUrls, JwksServer, TokenFactory, assert_problem
from test_restore_allowance import audit_details, headers, limited_app, used_today

from insights_api.contracts import EvidenceRecord, Judgement, Tier
from insights_api.db import Database
from insights_api.narrative.validator import MAX_CLAIMS
from insights_api.seed import DemoTenant, create_tenants
from insights_api.synth import generate_transactions, to_csv

TOGETHER = DemoTenant(
    id=UUID("99999999-9999-4999-8999-000000000001"),
    slug="spend-together",
    name="Spend Together Test",
    dataset_name="unused",
    publish=False,
)


class SlowJev:
    """A decision-tier model that says yes after a pause and counts its calls."""

    name = "jev"
    tier = Tier.DECISION

    def __init__(self) -> None:
        self.calls = 0

    async def is_supported(self, claim: str, evidence: Sequence[EvidenceRecord]) -> Judgement:
        self.calls += 1
        await asyncio.sleep(0.2)
        return Judgement(supported=True, score=0.95, confidence=None, provider=self.name)


@pytest.fixture
async def database(migrated: DatabaseUrls) -> AsyncIterator[Database]:
    owner = Database.connect(migrated.owner, pooled=False)
    try:
        await create_tenants(owner, (TOGETHER,))
    finally:
        await owner.dispose()
    db = Database.connect(migrated.runtime, pool_size=1)
    try:
        yield db
    finally:
        await db.dispose()


async def test_two_builds_started_together_stay_within_the_limit(
    migrated: DatabaseUrls, jwks_server: JwksServer, tokens: TokenFactory, database: Database
) -> None:
    model, limit = SlowJev(), MAX_CLAIMS  # room for one build's worst case, not two
    async with limited_app(migrated, jwks_server, model, limit) as client:
        dataset = await client.post(
            "/api/v1/datasets",
            headers=headers(tokens, TOGETHER),
            data={"name": "built twice at once"},
            files={"file": ("data.csv", to_csv(generate_transactions("orchard")), "text/csv")},
        )
        assert dataset.status_code == 201, dataset.text

        def build() -> Coroutine[Any, Any, httpx.Response]:
            return client.post(
                "/api/v1/profiles",
                headers=headers(tokens, TOGETHER),
                json={"dataset_id": dataset.json()["id"]},
            )

        first, second = await asyncio.gather(build(), build())

    by_status = sorted((first, second), key=lambda response: response.status_code)
    assert [response.status_code for response in by_status] == [201, 429], [
        response.text for response in by_status
    ]
    body = assert_problem(by_status[1], 429)
    assert body["detail"].startswith("Daily decision-model limit reached")
    assert 0 < model.calls <= limit
    assert await used_today(database, TOGETHER) == model.calls
    assert len(await audit_details(database, TOGETHER, "profile.build_refused")) == 1
