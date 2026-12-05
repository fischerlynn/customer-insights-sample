"""Workspace summary, reset and restore of the demo data."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import asyncpg
import httpx
import pytest
from support import (
    HARBOR_ID,
    ORCHARD_ID,
    DatabaseUrls,
    ScriptedProvider,
    TokenFactory,
    World,
    assert_problem,
    asyncpg_dsn,
)

from insights_api.seed import HARBOR

SET_TENANT = "SELECT set_config('app.tenant_id', $1, true)"
TABLES = ("datasets", "transactions", "profiles", "evidence", "profile_customers", "builds")

RESET = "/api/v1/workspace/reset"
RESTORE = "/api/v1/workspace/restore-demo"


async def _table_counts(owner_conn: asyncpg.Connection, tenant_id: UUID) -> dict[str, int]:
    counts: dict[str, int] = {}
    async with owner_conn.transaction():
        await owner_conn.execute(SET_TENANT, str(tenant_id))
        for table in TABLES:
            counts[table] = await owner_conn.fetchval(
                f"SELECT count(*) FROM {table} WHERE tenant_id = $1",  # noqa: S608
                tenant_id,
            )
    return counts


async def _workspace(api: httpx.AsyncClient, tokens: TokenFactory, user: str) -> dict[str, Any]:
    response = await api.get("/api/v1/workspace", headers=tokens.headers(user))
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


@pytest.fixture(scope="module")
async def harbor_reset(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World, migrated: DatabaseUrls
) -> dict[str, Any]:
    """Reset Harbor once for this module, recording Orchard's rows before and after."""
    owner = await asyncpg.connect(asyncpg_dsn(migrated.owner))
    try:
        harbor_before = await _table_counts(owner, HARBOR_ID)
        orchard_before = await _table_counts(owner, ORCHARD_ID)
        response = await api.post(
            RESET, headers=tokens.headers("harbor-admin"), json={"confirm": "harbor"}
        )
        harbor_after = await _table_counts(owner, HARBOR_ID)
        orchard_after = await _table_counts(owner, ORCHARD_ID)
    finally:
        await owner.close()
    assert response.status_code == 200, response.text
    return {
        "response": response.json(),
        "harbor_before": harbor_before,
        "harbor_after": harbor_after,
        "orchard_before": orchard_before,
        "orchard_after": orchard_after,
    }


@pytest.fixture(scope="module")
async def harbor_restored(
    api: httpx.AsyncClient,
    tokens: TokenFactory,
    harbor_reset: dict[str, Any],
    scripted_provider: ScriptedProvider,
) -> dict[str, Any]:
    scripted_provider.script = None
    response = await api.post(RESTORE, headers=tokens.headers("harbor-admin"))
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def test_workspace_summary_for_any_signed_in_user(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World
) -> None:
    body = await _workspace(api, tokens, "orchard-analyst")
    assert body["slug"] == "orchard"
    assert body["is_demo"] is True
    assert body["counts"]["datasets"] >= 1
    assert body["counts"]["profiles"] >= 1
    assert body["decision_calls_today"] >= 0
    assert body["decision_daily_limit"] == 200


async def test_a_test_tenant_is_not_a_demo(api: httpx.AsyncClient, tokens: TokenFactory) -> None:
    assert (await _workspace(api, tokens, "ledger-admin"))["is_demo"] is False


@pytest.mark.parametrize("path", [RESET, RESTORE])
async def test_an_analyst_is_forbidden(
    api: httpx.AsyncClient, tokens: TokenFactory, owner_conn: asyncpg.Connection, path: str
) -> None:
    before = await _table_counts(owner_conn, ORCHARD_ID)
    response = await api.post(
        path, headers=tokens.headers("orchard-analyst"), json={"confirm": "orchard"}
    )
    assert_problem(response, 403)
    assert await _table_counts(owner_conn, ORCHARD_ID) == before


@pytest.mark.parametrize("confirm", ["orchard", "Harbor", "harbor ", ""])
async def test_a_wrong_confirmation_is_refused(
    api: httpx.AsyncClient,
    tokens: TokenFactory,
    world: World,
    owner_conn: asyncpg.Connection,
    confirm: str,
) -> None:
    before = await _table_counts(owner_conn, HARBOR_ID)
    response = await api.post(
        RESET, headers=tokens.headers("harbor-admin"), json={"confirm": confirm}
    )
    assert_problem(response, 422)
    assert await _table_counts(owner_conn, HARBOR_ID) == before


async def test_restore_needs_a_demo_tenant(api: httpx.AsyncClient, tokens: TokenFactory) -> None:
    body = assert_problem(await api.post(RESTORE, headers=tokens.headers("ledger-admin")), 404)
    assert body["detail"] == "not a demo workspace"


async def test_restore_needs_an_empty_workspace(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World
) -> None:
    assert_problem(await api.post(RESTORE, headers=tokens.headers("orchard-admin")), 409)


async def test_reset_removes_only_the_callers_data(harbor_reset: dict[str, Any]) -> None:
    before, after = harbor_reset["harbor_before"], harbor_reset["harbor_after"]
    assert before["datasets"] > 0 and before["profiles"] > 0
    assert all(count == 0 for count in after.values()), after
    assert harbor_reset["orchard_after"] == harbor_reset["orchard_before"]
    assert harbor_reset["response"]["deleted"] == {
        "datasets": before["datasets"],
        "transactions": before["transactions"],
        "profiles": before["profiles"],
        "builds": before["builds"],
    }


async def test_the_audit_chain_verifies_after_reset(
    api: httpx.AsyncClient, tokens: TokenFactory, harbor_reset: dict[str, Any]
) -> None:
    headers = tokens.headers("harbor-admin")
    verify = (await api.get("/api/v1/admin/audit/verify", headers=headers)).json()
    assert verify["valid"] is True
    assert verify["first_invalid_seq"] is None
    listing = (await api.get("/api/v1/admin/audit", headers=headers, params={"limit": 200})).json()
    resets = [entry for entry in listing["items"] if entry["action"] == "workspace.reset"]
    assert resets, "the reset was not audited"
    assert resets[0]["actor"] == "harbor-admin"
    assert resets[0]["detail"] == {"deleted": harbor_reset["response"]["deleted"]}


async def test_restore_recreates_the_demo_state(
    api: httpx.AsyncClient, tokens: TokenFactory, harbor_restored: dict[str, Any]
) -> None:
    headers = tokens.headers("harbor-admin")
    datasets = (await api.get("/api/v1/datasets", headers=headers)).json()["items"]
    by_name = {item["name"]: item["status"] for item in datasets}
    assert by_name == {HARBOR.dataset_name: "accepted", HARBOR.rejected_dataset_name: "rejected"}
    profiles = (await api.get("/api/v1/profiles", headers=headers)).json()["items"]
    assert [p["status"] for p in profiles] == ["published" if HARBOR.publish else "validated"]
    assert harbor_restored == {"datasets": 2, "profiles": 1}

    summary = await _workspace(api, tokens, "harbor-admin")
    assert summary["counts"]["datasets"] == 2
    assert summary["counts"]["profiles"] == 1

    listing = (await api.get("/api/v1/admin/audit", headers=headers, params={"limit": 1})).json()
    assert listing["items"][0]["action"] == "workspace.restored"
    verify = (await api.get("/api/v1/admin/audit/verify", headers=headers)).json()
    assert verify["valid"] is True


async def test_restore_twice_is_a_conflict(
    api: httpx.AsyncClient, tokens: TokenFactory, harbor_restored: dict[str, Any]
) -> None:
    assert_problem(await api.post(RESTORE, headers=tokens.headers("harbor-admin")), 409)
