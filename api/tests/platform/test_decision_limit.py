"""The daily decision-call limit is enforced before a build asks any model for its summary.

A fake decision model of Jev's tier stands in for the hosted one (no network).
Each test uses its own tenant, so usage from other tests never reaches its sums.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import delete, func, select
from support import (
    DatabaseUrls,
    JwksServer,
    ScriptedProvider,
    TokenFactory,
    assert_problem,
    make_settings,
)

from insights_api.contracts import DecisionModel, EvidenceRecord, Judgement, Tier
from insights_api.db import Database
from insights_api.decisions import make_decision_model
from insights_api.main import create_app
from insights_api.models import AuditEntry, Build, Profile
from insights_api.narrative.validator import MAX_CLAIMS
from insights_api.seed import DemoTenant, create_tenants
from insights_api.services.decision_budget import decision_calls_today
from insights_api.synth import generate_transactions, to_csv


class FakeJev:
    """A decision-tier model that says yes to everything and counts its calls."""

    name = "jev"
    tier = Tier.DECISION

    def __init__(self) -> None:
        self.calls = 0

    async def is_supported(self, claim: str, evidence: Sequence[EvidenceRecord]) -> Judgement:
        self.calls += 1
        return Judgement(supported=True, score=0.95, confidence=None, provider=self.name)


def _tenant(n: int, slug: str) -> DemoTenant:
    return DemoTenant(
        id=UUID(f"55555555-5555-4555-8555-{n:012d}"),
        slug=f"limit-{slug}",
        name=f"Limit {slug.title()} Test",
        dataset_name="unused",
        publish=False,
    )


UNDER = _tenant(1, "under")
OVER = _tenant(2, "over")
UNLIMITED = _tenant(3, "unlimited")
DETERMINISTIC = _tenant(4, "deterministic")
SURVIVES = _tenant(5, "survives")
TENANTS = (UNDER, OVER, UNLIMITED, DETERMINISTIC, SURVIVES)


@pytest.fixture(scope="module")
async def limit_tenants(migrated: DatabaseUrls) -> DatabaseUrls:
    owner = Database.connect(migrated.owner, pooled=False)
    try:
        await create_tenants(owner, TENANTS)
    finally:
        await owner.dispose()
    return migrated


@pytest.fixture(scope="module")
def demo_bytes() -> bytes:
    return to_csv(generate_transactions("orchard"))


@pytest.fixture
async def database(limit_tenants: DatabaseUrls) -> AsyncIterator[Database]:
    db = Database.connect(limit_tenants.runtime, pool_size=1)
    try:
        yield db
    finally:
        await db.dispose()


@asynccontextmanager
async def limited_app(
    urls: DatabaseUrls, jwks: JwksServer, model: DecisionModel, limit: int
) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.MockTransport(jwks.handler)) as jwks_http:
        app = create_app(
            make_settings(urls, decision_daily_call_limit=limit, decision_provider=model.name),
            jwks_http_client=jwks_http,
            narrative_provider=ScriptedProvider(),
            decision_model=model,
        )
        transport = httpx.ASGITransport(app=app)
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=transport, base_url="http://api.test") as client,
        ):
            yield client


def headers(tokens: TokenFactory, tenant: DemoTenant) -> dict[str, str]:
    token = tokens(
        "orchard-admin", overrides={"tenant_id": str(tenant.id), "sub": f"{tenant.slug}-admin"}
    )
    return {"Authorization": f"Bearer {token}"}


async def upload_dataset(
    client: httpx.AsyncClient, tokens: TokenFactory, tenant: DemoTenant, data: bytes
) -> str:
    response = await client.post(
        "/api/v1/datasets",
        headers=headers(tokens, tenant),
        data={"name": f"{tenant.slug} {uuid.uuid4().hex[:6]}"},
        files={"file": ("data.csv", data, "text/csv")},
    )
    assert response.status_code == 201, response.text
    dataset_id: str = response.json()["id"]
    return dataset_id


async def post_build(
    client: httpx.AsyncClient, tokens: TokenFactory, tenant: DemoTenant, dataset_id: str
) -> tuple[str, httpx.Response]:
    build_id = str(uuid.uuid4())
    response = await client.post(
        "/api/v1/profiles",
        headers=headers(tokens, tenant),
        json={"dataset_id": dataset_id, "build_id": build_id},
    )
    return build_id, response


async def refusals(database: Database, tenant: DemoTenant) -> list[dict[str, Any]]:
    async with database.tenant_session(tenant.id) as session:
        rows = await session.scalars(
            select(AuditEntry.detail)
            .where(AuditEntry.tenant_id == tenant.id, AuditEntry.action == "profile.build_refused")
            .order_by(AuditEntry.seq)
        )
        return [dict(row) for row in rows]


async def used_today(database: Database, tenant: DemoTenant) -> int:
    async with database.tenant_session(tenant.id) as session:
        return await decision_calls_today(session, tenant.id)


async def test_a_build_under_the_limit_runs_and_is_counted(
    limit_tenants: DatabaseUrls,
    jwks_server: JwksServer,
    tokens: TokenFactory,
    demo_bytes: bytes,
    database: Database,
) -> None:
    model = FakeJev()
    async with limited_app(limit_tenants, jwks_server, model, limit=MAX_CLAIMS) as client:
        dataset_id = await upload_dataset(client, tokens, UNDER, demo_bytes)
        build_id, response = await post_build(client, tokens, UNDER, dataset_id)
        assert response.status_code == 201, response.text
        record = await client.get(f"/api/v1/builds/{build_id}", headers=headers(tokens, UNDER))
    assert model.calls > 0
    assert record.json()["status"] == "succeeded"
    assert record.json()["decision_calls"] == model.calls
    assert await used_today(database, UNDER) == model.calls
    assert await refusals(database, UNDER) == []


async def test_a_build_over_the_limit_is_refused_before_any_model_call(
    limit_tenants: DatabaseUrls,
    jwks_server: JwksServer,
    tokens: TokenFactory,
    demo_bytes: bytes,
    database: Database,
) -> None:
    model = FakeJev()
    limit = MAX_CLAIMS + 1
    async with limited_app(limit_tenants, jwks_server, model, limit=limit) as client:
        dataset_id = await upload_dataset(client, tokens, OVER, demo_bytes)
        _, first = await post_build(client, tokens, OVER, dataset_id)
        assert first.status_code == 201, first.text
        used = model.calls
        assert used >= 2  # so fewer than MAX_CLAIMS calls remain

        build_id, refused = await post_build(client, tokens, OVER, dataset_id)
        body = assert_problem(refused, 429)
        assert "limit" in body["detail"].lower()
        assert f"up to {MAX_CLAIMS} calls" in body["detail"]
        assert int(refused.headers["retry-after"]) > 0
        assert model.calls == used  # the refused build asked the model nothing

        record = (
            await client.get(f"/api/v1/builds/{build_id}", headers=headers(tokens, OVER))
        ).json()
    assert record["status"] == "failed"
    assert record["error"] == body["detail"]
    assert record["profile_id"] is None
    last = record["stages"][-1]
    assert (last["stage"], last["status"], last["summary"]) == (
        "narrative",
        "failed",
        body["detail"],
    )

    [refusal] = await refusals(database, OVER)
    assert refusal == {
        "dataset_id": dataset_id,
        "build_id": build_id,
        "estimated_calls": MAX_CLAIMS,
        "used_today": used,
        "remaining_today": limit - used,
        "daily_limit": limit,
        "resets_at": refusal["resets_at"],
    }
    assert await used_today(database, OVER) == used


async def test_a_limit_of_zero_means_unlimited(
    limit_tenants: DatabaseUrls,
    jwks_server: JwksServer,
    tokens: TokenFactory,
    demo_bytes: bytes,
    database: Database,
) -> None:
    model = FakeJev()
    async with limited_app(limit_tenants, jwks_server, model, limit=0) as client:
        dataset_id = await upload_dataset(client, tokens, UNLIMITED, demo_bytes)
        for _ in range(3):
            _, response = await post_build(client, tokens, UNLIMITED, dataset_id)
            assert response.status_code == 201, response.text
    assert await used_today(database, UNLIMITED) == model.calls > 0
    assert await refusals(database, UNLIMITED) == []


async def test_the_deterministic_provider_is_never_limited(
    limit_tenants: DatabaseUrls,
    jwks_server: JwksServer,
    tokens: TokenFactory,
    demo_bytes: bytes,
    database: Database,
) -> None:
    model = make_decision_model("deterministic")
    async with limited_app(limit_tenants, jwks_server, model, limit=1) as client:
        dataset_id = await upload_dataset(client, tokens, DETERMINISTIC, demo_bytes)
        for _ in range(2):
            _, response = await post_build(client, tokens, DETERMINISTIC, dataset_id)
            assert response.status_code == 201, response.text
    assert await used_today(database, DETERMINISTIC) == 0
    assert await refusals(database, DETERMINISTIC) == []


async def test_the_count_survives_deleting_builds_and_profiles(
    limit_tenants: DatabaseUrls,
    jwks_server: JwksServer,
    tokens: TokenFactory,
    demo_bytes: bytes,
    database: Database,
) -> None:
    model = FakeJev()
    limit = MAX_CLAIMS + 1
    async with limited_app(limit_tenants, jwks_server, model, limit=limit) as client:
        dataset_id = await upload_dataset(client, tokens, SURVIVES, demo_bytes)
        _, first = await post_build(client, tokens, SURVIVES, dataset_id)
        assert first.status_code == 201, first.text
        used = model.calls

        async with database.tenant_session(SURVIVES.id) as session:
            await session.execute(delete(Profile).where(Profile.tenant_id == SURVIVES.id))
            await session.execute(delete(Build).where(Build.tenant_id == SURVIVES.id))
        async with database.tenant_session(SURVIVES.id) as session:
            for table in (Profile, Build):
                remaining = await session.scalar(
                    select(func.count()).select_from(table).where(table.tenant_id == SURVIVES.id)
                )
                assert remaining == 0
        assert await used_today(database, SURVIVES) == used

        _, refused = await post_build(client, tokens, SURVIVES, dataset_id)
        assert_problem(refused, 429)
    assert model.calls == used
    [refusal] = await refusals(database, SURVIVES)
    assert refusal["used_today"] == used
