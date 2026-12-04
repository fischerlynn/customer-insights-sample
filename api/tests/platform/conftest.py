"""Fixtures for the platform tests: a migrated database, signed tokens, the app.

Nothing here is autouse, so ``tests/unit`` runs without PostgreSQL. Tests that
touch the database request ``migrated`` (directly or through ``api``) and are
skipped when ``TEST_DATABASE_URL`` / ``TEST_MIGRATION_DATABASE_URL`` are unset.

Tokens are signed with an RSA key generated here and the JWKS is served via
``httpx.MockTransport`` injected into the app, so the real validation path
(JWKS fetch, kid lookup, signature, claims) runs for every request.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import asyncpg
import httpx
import pytest
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import rsa
from support import (
    LEDGER_TENANT,
    DatabaseUrls,
    JwksServer,
    ScriptedProvider,
    TokenFactory,
    World,
    asyncpg_dsn,
    build,
    jwks_for,
    running_app,
    upload,
)

from insights_api.db import Database
from insights_api.seed import DEMO_TENANTS, create_tenants
from insights_api.synth import generate_transactions, to_csv

API_DIR = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def database_urls() -> DatabaseUrls:
    runtime = os.environ.get("TEST_DATABASE_URL")
    owner = os.environ.get("TEST_MIGRATION_DATABASE_URL")
    if not runtime or not owner:
        pytest.skip("TEST_DATABASE_URL and TEST_MIGRATION_DATABASE_URL are required")
    return DatabaseUrls(runtime=runtime, owner=owner)


async def _reset_schema(owner_url: str) -> None:
    connection = await asyncpg.connect(asyncpg_dsn(owner_url))
    try:
        await connection.execute("DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;")
    finally:
        await connection.close()


async def _create_test_tenants(owner_url: str) -> None:
    owner = Database.connect(owner_url, pooled=False)
    try:
        await create_tenants(owner, (*DEMO_TENANTS, LEDGER_TENANT))
    finally:
        await owner.dispose()


@pytest.fixture(scope="session")
def migrated(database_urls: DatabaseUrls) -> DatabaseUrls:
    """Drop and recreate the schema, run the Alembic migration, create the tenants. Once."""
    asyncio.run(_reset_schema(database_urls.owner))
    config = Config(str(API_DIR / "alembic.ini"))
    config.attributes["database_url"] = database_urls.owner
    config.attributes["configure_logger"] = False
    command.upgrade(config, "head")
    asyncio.run(_create_test_tenants(database_urls.owner))
    return database_urls


@pytest.fixture(scope="session")
def signing_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="session")
def tokens(signing_key: rsa.RSAPrivateKey) -> TokenFactory:
    return TokenFactory(signing_key)


@pytest.fixture(scope="session")
def jwks_server(signing_key: rsa.RSAPrivateKey) -> JwksServer:
    return JwksServer(jwks_for(signing_key))


@pytest.fixture(scope="session")
def scripted_provider() -> ScriptedProvider:
    return ScriptedProvider()


@pytest.fixture
def provider(scripted_provider: ScriptedProvider) -> Iterator[ScriptedProvider]:
    """The session app's narrative provider, reset to the stub after each test."""
    scripted_provider.script = None
    yield scripted_provider
    scripted_provider.script = None


@pytest.fixture(scope="session")
async def api(
    migrated: DatabaseUrls, jwks_server: JwksServer, scripted_provider: ScriptedProvider
) -> AsyncIterator[httpx.AsyncClient]:
    async with running_app(migrated, jwks_server, scripted_provider) as (_, client):
        yield client


@pytest.fixture(scope="session")
def demo_csv() -> dict[str, bytes]:
    return {slug: to_csv(generate_transactions(slug)) for slug in ("orchard", "harbor")}


async def _tenant_world(
    client: httpx.AsyncClient, tokens: TokenFactory, slug: str, data: bytes
) -> tuple[dict[str, Any], dict[str, Any], str]:
    uploaded = await upload(client, tokens, f"{slug}-admin", f"{slug} shared", data)
    assert uploaded.status_code == 201, uploaded.text
    dataset = uploaded.json()
    built = await build(client, tokens, f"{slug}-analyst", dataset["id"])
    assert built.status_code == 201, built.text
    profile = built.json()
    customers = await client.get(
        "/api/v1/customers",
        headers=tokens.headers(f"{slug}-analyst"),
        params={"profile_id": profile["id"], "limit": 1},
    )
    assert customers.status_code == 200, customers.text
    return dataset, profile, customers.json()["items"][0]["customer_ref"]


@pytest.fixture(scope="session")
async def world(api: httpx.AsyncClient, tokens: TokenFactory, demo_csv: dict[str, bytes]) -> World:
    orchard = await _tenant_world(api, tokens, "orchard", demo_csv["orchard"])
    harbor = await _tenant_world(api, tokens, "harbor", demo_csv["harbor"])
    return World(*orchard, *harbor)


@pytest.fixture
async def runtime_conn(migrated: DatabaseUrls) -> AsyncIterator[asyncpg.Connection]:
    """A raw asyncpg connection as ``insights_api``: no application code, no filters."""
    connection = await asyncpg.connect(asyncpg_dsn(migrated.runtime))
    try:
        yield connection
    finally:
        await connection.close()


@pytest.fixture
async def owner_conn(migrated: DatabaseUrls) -> AsyncIterator[asyncpg.Connection]:
    connection = await asyncpg.connect(asyncpg_dsn(migrated.owner))
    try:
        yield connection
    finally:
        await connection.close()
