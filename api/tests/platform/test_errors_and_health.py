"""One error format everywhere, X-Request-ID on every response, health probes."""

from __future__ import annotations

import uuid

import httpx
from support import (
    DatabaseUrls,
    JwksServer,
    ScriptedProvider,
    TokenFactory,
    assert_problem,
    running_app,
)

from insights_api.config import BuildSettings


async def test_401_403_404_422_are_problem_documents(
    api: httpx.AsyncClient, tokens: TokenFactory
) -> None:
    assert_problem(await api.get("/api/v1/datasets"), 401)
    assert_problem(
        await api.get("/api/v1/admin/audit", headers=tokens.headers("orchard-analyst")), 403
    )
    not_found = assert_problem(
        await api.get(f"/api/v1/datasets/{uuid.uuid4()}", headers=tokens.headers()), 404
    )
    assert not_found["instance"].startswith("/api/v1/datasets/")
    invalid = assert_problem(
        await api.get("/api/v1/datasets/not-a-uuid", headers=tokens.headers()), 422
    )
    assert [e["field"] for e in invalid["errors"]] == ["dataset_id"]
    body = assert_problem(
        await api.post("/api/v1/profiles", headers=tokens.headers(), json={"nope": 1}), 422
    )
    assert {e["field"] for e in body["errors"]} == {"dataset_id", "nope"}


async def test_unknown_route_is_a_problem_document(api: httpx.AsyncClient) -> None:
    assert_problem(await api.get("/api/v1/nothing-here"), 404)


async def test_incoming_request_id_is_echoed_and_bad_ones_replaced(api: httpx.AsyncClient) -> None:
    echoed = await api.get("/healthz", headers={"X-Request-ID": "trace-abc.123"})
    assert echoed.headers["x-request-id"] == "trace-abc.123"
    replaced = await api.get("/healthz", headers={"X-Request-ID": "bad id\twith spaces"})
    assert replaced.headers["x-request-id"] != "bad id\twith spaces"
    assert len(replaced.headers["x-request-id"]) == 32


async def test_unhandled_exception_is_a_500_problem_with_request_id(
    migrated: DatabaseUrls, jwks_server: JwksServer, scripted_provider: ScriptedProvider
) -> None:
    async with running_app(migrated, jwks_server, scripted_provider) as (app, client):

        async def boom() -> None:
            raise RuntimeError("secret internal detail")

        app.add_api_route("/boom", boom)
        response = await client.get("/boom")
    body = assert_problem(response, 500)
    assert "secret internal detail" not in response.text
    assert body["detail"] == "An unexpected error occurred."


async def test_health_and_readiness(api: httpx.AsyncClient) -> None:
    health = await api.get("/healthz")
    assert health.json() == {"status": "ok", "build": BuildSettings().build_commit}
    assert "x-request-id" in health.headers
    ready = await api.get("/readyz")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ok", "checks": {"database": "ok"}}


async def test_readiness_fails_when_the_database_is_down(
    migrated: DatabaseUrls, jwks_server: JwksServer, scripted_provider: ScriptedProvider
) -> None:
    unreachable = DatabaseUrls(
        runtime="postgresql+asyncpg://nobody:nothing@127.0.0.1:1/none", owner=migrated.owner
    )
    async with running_app(unreachable, jwks_server, scripted_provider) as (_, client):
        response = await client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "checks": {"database": "error"}}
