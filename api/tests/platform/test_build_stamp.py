"""``/healthz`` and ``/me`` report the deployed build from BUILD_COMMIT."""

from __future__ import annotations

from support import DatabaseUrls, JwksServer, ScriptedProvider, TokenFactory, running_app


async def test_build_commit_is_reported_by_healthz_and_me(
    migrated: DatabaseUrls,
    jwks_server: JwksServer,
    scripted_provider: ScriptedProvider,
    tokens: TokenFactory,
) -> None:
    app = running_app(migrated, jwks_server, scripted_provider, build_commit="abc1234")
    async with app as (_, client):
        health = await client.get("/healthz")
        assert health.json() == {"status": "ok", "build": "abc1234"}
        me = await client.get("/api/v1/me", headers=tokens.headers("orchard-analyst"))
        assert me.status_code == 200, me.text
        assert me.json()["build"] == "abc1234"
