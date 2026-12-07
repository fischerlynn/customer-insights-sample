"""Restoring the demo data respects the paid daily allowance of decision-model calls.

A restore builds a profile, so before it loads anything it must check that its
worst case fits what is left today; otherwise it answers 429 like a refused
build and leaves the workspace empty. Calls spent by a build that then fails
count too, and a workspace reset cannot clear them.

Each test uses its own tenant, registered as a demo tenant for the test, so
usage from other tests never reaches its sums. A fake decision model of Jev's
tier stands in for the hosted one (no network).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import func, select
from support import (
    DatabaseUrls,
    JwksServer,
    ScriptedProvider,
    TokenFactory,
    assert_problem,
    make_settings,
)

from insights_api import seed
from insights_api.contracts import DecisionModel, EvidenceRecord, Judgement, Tier
from insights_api.db import Database
from insights_api.decisions import make_decision_model
from insights_api.main import create_app
from insights_api.models import AuditEntry, Build, Dataset, Profile, Transaction
from insights_api.narrative.validator import MAX_CLAIMS
from insights_api.seed import DemoTenant, create_tenants
from insights_api.services import audit, profiles
from insights_api.services import workspace as workspace_service
from insights_api.services.decision_budget import decision_calls_today
from insights_api.synth import generate_transactions, to_csv

RESTORE = "/api/v1/workspace/restore-demo"
RESET = "/api/v1/workspace/reset"
WORKSPACE = "/api/v1/workspace"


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
        id=UUID(f"66666666-6666-4666-8666-{n:012d}"),
        slug=f"restore-{slug}",
        name=f"Restore {slug.title()} Test",
        dataset_name="Restore test purchase history",
        publish=True,
    )


REACHED = _tenant(1, "reached")
NEARLY = _tenant(2, "nearly")
FITS = _tenant(3, "fits")
UNLIMITED = _tenant(4, "unlimited")
DETERMINISTIC = _tenant(5, "deterministic")
FAILED = _tenant(6, "failed")
ROLLBACK = _tenant(7, "rollback")
TENANTS = (REACHED, NEARLY, FITS, UNLIMITED, DETERMINISTIC, FAILED, ROLLBACK)


@pytest.fixture(scope="module")
async def restore_tenants(migrated: DatabaseUrls) -> DatabaseUrls:
    owner = Database.connect(migrated.owner, pooled=False)
    try:
        await create_tenants(owner, TENANTS)
    finally:
        await owner.dispose()
    return migrated


@pytest.fixture(autouse=True)
def demo_tenants(monkeypatch: pytest.MonkeyPatch) -> None:
    """Treat this module's tenants as demo tenants whose data follows Orchard's recipe."""
    by_id = {tenant.id: tenant for tenant in TENANTS}
    real_find, real_generate = seed.find_demo_tenant, seed.generate_transactions

    def find(tenant_id: UUID) -> DemoTenant | None:
        return by_id.get(tenant_id) or real_find(tenant_id)

    def generate(tenant: str) -> Any:
        return real_generate("orchard" if tenant.startswith("restore-") else tenant)

    monkeypatch.setattr(workspace_service, "find_demo_tenant", find)
    monkeypatch.setattr(seed, "generate_transactions", generate)


@pytest.fixture
async def database(restore_tenants: DatabaseUrls) -> AsyncIterator[Database]:
    db = Database.connect(restore_tenants.runtime, pool_size=1)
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
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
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


async def spend(database: Database, tenant: DemoTenant, calls: int) -> None:
    """Record ``calls`` decision calls as already used today by an earlier build."""
    async with database.tenant_session(tenant.id) as session:
        await audit.append(
            session,
            tenant_id=tenant.id,
            actor="earlier-build",
            action="profile.built",
            resource=f"tenant:{tenant.id}",
            detail={"decision_calls": calls},
        )


async def used_today(database: Database, tenant: DemoTenant) -> int:
    async with database.tenant_session(tenant.id) as session:
        return await decision_calls_today(session, tenant.id)


async def row_counts(database: Database, tenant: DemoTenant) -> dict[str, int]:
    counts: dict[str, int] = {}
    async with database.tenant_session(tenant.id) as session:
        for table in (Dataset, Transaction, Profile, Build):
            counts[table.__tablename__] = int(
                await session.scalar(
                    select(func.count()).select_from(table).where(table.tenant_id == tenant.id)
                )
                or 0
            )
    return counts


async def audit_details(database: Database, tenant: DemoTenant, action: str) -> list[Any]:
    async with database.tenant_session(tenant.id) as session:
        rows = await session.scalars(
            select(AuditEntry.detail)
            .where(AuditEntry.tenant_id == tenant.id, AuditEntry.action == action)
            .order_by(AuditEntry.seq)
        )
        return [dict(row) for row in rows]


async def affordable(client: httpx.AsyncClient, tokens: TokenFactory, tenant: DemoTenant) -> Any:
    response = await client.get(WORKSPACE, headers=headers(tokens, tenant))
    assert response.status_code == 200, response.text
    return response.json()["restore_affordable"]


def assert_empty(counts: dict[str, int]) -> None:
    assert all(count == 0 for count in counts.values()), counts


async def assert_refused(
    client: httpx.AsyncClient,
    tokens: TokenFactory,
    database: Database,
    model: FakeJev,
    tenant: DemoTenant,
    *,
    used: int,
    limit: int,
) -> None:
    refused = await client.post(RESTORE, headers=headers(tokens, tenant))
    body = assert_problem(refused, 429)
    assert body["detail"].startswith("Daily decision-model limit reached")
    assert f"up to {MAX_CLAIMS} calls" in body["detail"]
    assert "00:00 UTC" in body["detail"]
    assert int(refused.headers["retry-after"]) > 0
    assert model.calls == 0  # nothing was asked of the model
    assert_empty(await row_counts(database, tenant))  # nothing was loaded
    [entry] = await audit_details(database, tenant, "workspace.restore_refused")
    assert entry == {
        "estimated_calls": MAX_CLAIMS,
        "used_today": used,
        "remaining_today": max(0, limit - used),
        "daily_limit": limit,
        "resets_at": entry["resets_at"],
    }
    assert await audit_details(database, tenant, "workspace.restored") == []
    assert await used_today(database, tenant) == used


async def test_a_restore_is_refused_when_the_limit_is_reached(
    restore_tenants: DatabaseUrls, jwks_server: JwksServer, tokens: TokenFactory, database: Database
) -> None:
    model, limit = FakeJev(), 50
    await spend(database, REACHED, limit)
    async with limited_app(restore_tenants, jwks_server, model, limit) as client:
        assert await affordable(client, tokens, REACHED) is False
        await assert_refused(client, tokens, database, model, REACHED, used=limit, limit=limit)


async def test_a_restore_is_refused_when_its_worst_case_does_not_fit(
    restore_tenants: DatabaseUrls, jwks_server: JwksServer, tokens: TokenFactory, database: Database
) -> None:
    model, limit = FakeJev(), MAX_CLAIMS + 5
    used = 6  # one call fewer than a restore could need remains
    await spend(database, NEARLY, used)
    async with limited_app(restore_tenants, jwks_server, model, limit) as client:
        assert await affordable(client, tokens, NEARLY) is False
        await assert_refused(client, tokens, database, model, NEARLY, used=used, limit=limit)


async def test_a_restore_that_fits_runs_and_is_counted(
    restore_tenants: DatabaseUrls, jwks_server: JwksServer, tokens: TokenFactory, database: Database
) -> None:
    model, limit = FakeJev(), MAX_CLAIMS + 5
    await spend(database, FITS, 5)  # exactly the worst case remains
    async with limited_app(restore_tenants, jwks_server, model, limit) as client:
        assert await affordable(client, tokens, FITS) is True
        response = await client.post(RESTORE, headers=headers(tokens, FITS))
        assert response.status_code == 200, response.text
        assert response.json() == {"datasets": 1, "profiles": 1}
    assert 0 < model.calls <= MAX_CLAIMS
    assert await used_today(database, FITS) == 5 + model.calls
    assert await audit_details(database, FITS, "workspace.restore_refused") == []


async def test_a_limit_of_zero_never_refuses_a_restore(
    restore_tenants: DatabaseUrls, jwks_server: JwksServer, tokens: TokenFactory, database: Database
) -> None:
    model = FakeJev()
    await spend(database, UNLIMITED, 10_000)
    async with limited_app(restore_tenants, jwks_server, model, 0) as client:
        assert await affordable(client, tokens, UNLIMITED) is True
        response = await client.post(RESTORE, headers=headers(tokens, UNLIMITED))
        assert response.status_code == 200, response.text
    assert model.calls > 0
    assert await audit_details(database, UNLIMITED, "workspace.restore_refused") == []


async def test_a_deterministic_decision_model_is_never_limited(
    restore_tenants: DatabaseUrls, jwks_server: JwksServer, tokens: TokenFactory, database: Database
) -> None:
    model, limit = make_decision_model("deterministic"), 1
    await spend(database, DETERMINISTIC, limit)
    async with limited_app(restore_tenants, jwks_server, model, limit) as client:
        assert await affordable(client, tokens, DETERMINISTIC) is True
        response = await client.post(RESTORE, headers=headers(tokens, DETERMINISTIC))
        assert response.status_code == 200, response.text
    assert await used_today(database, DETERMINISTIC) == limit
    assert await audit_details(database, DETERMINISTIC, "workspace.restore_refused") == []


def _fail_after_narration(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every build fail after its summary was checked, so its calls are already spent."""

    def broken(**_: Any) -> Any:
        raise RuntimeError("storage failed")

    monkeypatch.setattr(profiles, "_profile_row", broken)


async def test_calls_of_a_failed_build_count_and_survive_a_reset(
    restore_tenants: DatabaseUrls,
    jwks_server: JwksServer,
    tokens: TokenFactory,
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, limit = FakeJev(), 100
    async with limited_app(restore_tenants, jwks_server, model, limit) as client:
        dataset = await client.post(
            "/api/v1/datasets",
            headers=headers(tokens, FAILED),
            data={"name": "failing build"},
            files={"file": ("data.csv", to_csv(generate_transactions("orchard")), "text/csv")},
        )
        assert dataset.status_code == 201, dataset.text
        _fail_after_narration(monkeypatch)
        build = await client.post(
            "/api/v1/profiles",
            headers=headers(tokens, FAILED),
            json={"dataset_id": dataset.json()["id"]},
        )
        assert build.status_code == 500
        assert model.calls > 0
        assert await used_today(database, FAILED) == model.calls

        reset = await client.post(
            RESET, headers=headers(tokens, FAILED), json={"confirm": FAILED.slug}
        )
        assert reset.status_code == 200, reset.text
        assert_empty(await row_counts(database, FAILED))
        assert await used_today(database, FAILED) == model.calls
        workspace = (await client.get(WORKSPACE, headers=headers(tokens, FAILED))).json()
        assert workspace["decision_calls_today"] == model.calls


async def test_a_restore_that_fails_part_way_leaves_the_workspace_empty(
    restore_tenants: DatabaseUrls,
    jwks_server: JwksServer,
    tokens: TokenFactory,
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, limit = FakeJev(), 100
    _fail_after_narration(monkeypatch)
    async with limited_app(restore_tenants, jwks_server, model, limit) as client:
        response = await client.post(RESTORE, headers=headers(tokens, ROLLBACK))
        assert response.status_code == 500
    assert model.calls > 0
    assert_empty(await row_counts(database, ROLLBACK))
    assert await used_today(database, ROLLBACK) == model.calls
    assert await audit_details(database, ROLLBACK, "workspace.restored") == []
