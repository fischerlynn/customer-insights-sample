"""Row-level security at the database, with no application code in the way.

Every query here runs on a raw asyncpg connection as ``insights_api`` without
any ``WHERE tenant_id = ...``: only the policies stand between tenants.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from uuid import UUID

import asyncpg
import pytest
from sqlalchemy import text
from support import HARBOR_ID, ORCHARD_ID, DatabaseUrls

from insights_api.db import Database

SET_TENANT = "SELECT set_config('app.tenant_id', $1, true)"


async def insert_dataset(owner: asyncpg.Connection, tenant_id: UUID) -> UUID:
    """Insert a dataset as the owner (also subject to FORCE RLS, so it sets the tenant)."""
    dataset_id = uuid.uuid4()
    async with owner.transaction():
        await owner.execute(SET_TENANT, str(tenant_id))
        await owner.execute(
            """
            INSERT INTO datasets (tenant_id, id, name, status, row_count, customer_count,
                                  sha256, uploaded_by, created_at, gate_report)
            VALUES ($1, $2, 'rls probe', 'accepted', 0, 0, 'x', 'test', now(), '{}')
            """,
            tenant_id,
            dataset_id,
        )
    return dataset_id


@pytest.fixture
async def two_datasets(owner_conn: asyncpg.Connection) -> AsyncIterator[tuple[UUID, UUID]]:
    """Two bare probe rows, removed afterwards so they never reach the API tests."""
    probes = {ORCHARD_ID: await insert_dataset(owner_conn, ORCHARD_ID)}
    probes[HARBOR_ID] = await insert_dataset(owner_conn, HARBOR_ID)
    yield probes[ORCHARD_ID], probes[HARBOR_ID]
    for tenant_id, dataset_id in probes.items():
        async with owner_conn.transaction():
            await owner_conn.execute(SET_TENANT, str(tenant_id))
            await owner_conn.execute("DELETE FROM datasets WHERE id = $1", dataset_id)


async def test_role_cannot_bypass_rls(runtime_conn: asyncpg.Connection) -> None:
    row = await runtime_conn.fetchrow(
        "SELECT rolbypassrls, rolsuper FROM pg_roles WHERE rolname = current_user"
    )
    assert row is not None
    assert row["rolbypassrls"] is False and row["rolsuper"] is False


@pytest.mark.usefixtures("two_datasets")
async def test_no_tenant_set_returns_no_rows(runtime_conn: asyncpg.Connection) -> None:
    for table in (
        "tenants",
        "datasets",
        "transactions",
        "profiles",
        "evidence",
        "profile_customers",
        "audit_log",
    ):
        assert await runtime_conn.fetchval(f"SELECT count(*) FROM {table}") == 0, table  # noqa: S608


async def test_tenant_cannot_select_update_or_delete_another_tenants_rows(
    runtime_conn: asyncpg.Connection,
    owner_conn: asyncpg.Connection,
    two_datasets: tuple[UUID, UUID],
) -> None:
    orchard_dataset, harbor_dataset = two_datasets
    async with runtime_conn.transaction():
        await runtime_conn.execute(SET_TENANT, str(ORCHARD_ID))
        assert (
            await runtime_conn.fetchval(
                "SELECT count(*) FROM datasets WHERE id = $1", orchard_dataset
            )
            == 1
        )
        assert (
            await runtime_conn.fetchval(
                "SELECT count(*) FROM datasets WHERE id = $1", harbor_dataset
            )
            == 0
        )
        assert (
            await runtime_conn.fetchval(
                "SELECT count(*) FROM datasets WHERE tenant_id = $1", HARBOR_ID
            )
            == 0
        )
        assert (
            await runtime_conn.execute(
                "UPDATE datasets SET name = 'hijacked' WHERE id = $1", harbor_dataset
            )
            == "UPDATE 0"
        )
        assert (
            await runtime_conn.execute("DELETE FROM datasets WHERE id = $1", harbor_dataset)
            == "DELETE 0"
        )

    async with owner_conn.transaction():
        await owner_conn.execute(SET_TENANT, str(HARBOR_ID))
        assert (
            await owner_conn.fetchval("SELECT name FROM datasets WHERE id = $1", harbor_dataset)
            == "rls probe"
        )


async def test_insert_with_another_tenants_id_fails_the_policy(
    runtime_conn: asyncpg.Connection,
) -> None:
    with pytest.raises(asyncpg.InsufficientPrivilegeError, match="row-level security"):
        async with runtime_conn.transaction():
            await runtime_conn.execute(SET_TENANT, str(ORCHARD_ID))
            await runtime_conn.execute(
                """
                INSERT INTO datasets (tenant_id, id, name, status, row_count, customer_count,
                                      sha256, uploaded_by, created_at, gate_report)
                VALUES ($1, $2, 'smuggled', 'accepted', 0, 0, 'x', 'test', now(), '{}')
                """,
                HARBOR_ID,
                uuid.uuid4(),
            )


async def test_moving_a_row_to_another_tenant_fails_the_policy(
    runtime_conn: asyncpg.Connection, two_datasets: tuple[UUID, UUID]
) -> None:
    orchard_dataset, _ = two_datasets
    with pytest.raises(asyncpg.InsufficientPrivilegeError, match="row-level security"):
        async with runtime_conn.transaction():
            await runtime_conn.execute(SET_TENANT, str(ORCHARD_ID))
            await runtime_conn.execute(
                "UPDATE datasets SET tenant_id = $1 WHERE id = $2", HARBOR_ID, orchard_dataset
            )


async def test_child_row_cannot_reference_another_tenants_parent(
    runtime_conn: asyncpg.Connection, two_datasets: tuple[UUID, UUID]
) -> None:
    _, harbor_dataset = two_datasets
    with pytest.raises(asyncpg.ForeignKeyViolationError):
        async with runtime_conn.transaction():
            await runtime_conn.execute(SET_TENANT, str(ORCHARD_ID))
            await runtime_conn.execute(
                """
                INSERT INTO transactions (tenant_id, dataset_id, customer_ref, occurred_at,
                                          amount_cents, category, channel)
                VALUES ($1, $2, 'c_0000000001', now(), 100, 'x', 'web')
                """,
                ORCHARD_ID,
                harbor_dataset,
            )


@pytest.mark.usefixtures("two_datasets")
async def test_tenant_setting_does_not_survive_the_transaction(migrated: DatabaseUrls) -> None:
    database = Database.connect(migrated.runtime, pool_size=1)
    try:
        async with database.tenant_session(ORCHARD_ID) as session:
            pid = await session.scalar(text("SELECT pg_backend_pid()"))
            assert await session.scalar(text("SELECT count(*) FROM datasets")) > 0

        async with database.engine.connect() as connection:
            assert await connection.scalar(text("SELECT pg_backend_pid()")) == pid
            setting = await connection.scalar(text("SELECT current_setting('app.tenant_id', true)"))
            assert setting in (None, "")
            assert await connection.scalar(text("SELECT count(*) FROM datasets")) == 0
    finally:
        await database.dispose()


async def test_runtime_role_privileges_on_tenants(runtime_conn: asyncpg.Connection) -> None:
    async with runtime_conn.transaction():
        await runtime_conn.execute(SET_TENANT, str(ORCHARD_ID))
        assert await runtime_conn.fetchval("SELECT slug FROM tenants") == "orchard"
    with pytest.raises(asyncpg.InsufficientPrivilegeError, match="permission denied"):
        async with runtime_conn.transaction():
            await runtime_conn.execute(SET_TENANT, str(ORCHARD_ID))
            await runtime_conn.execute("UPDATE tenants SET name = 'renamed'")
