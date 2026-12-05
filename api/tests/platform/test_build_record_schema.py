"""Row-level security and privileges for the build record (migration 0002).

As in ``test_row_level_security.py``, every query runs on a raw asyncpg
connection without ``WHERE tenant_id = ...``: only the policies and grants
stand between tenants.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID

import asyncpg
import pytest
from support import HARBOR_ID, ORCHARD_ID

SET_TENANT = "SELECT set_config('app.tenant_id', $1, true)"


@dataclass(frozen=True)
class Probe:
    dataset_id: UUID
    build_id: UUID


async def insert_build(owner: asyncpg.Connection, tenant_id: UUID) -> Probe:
    """A dataset, a build and one stage, inserted as the owner (FORCE RLS applies to it too)."""
    probe = Probe(dataset_id=uuid.uuid4(), build_id=uuid.uuid4())
    async with owner.transaction():
        await owner.execute(SET_TENANT, str(tenant_id))
        await owner.execute(
            """
            INSERT INTO datasets (tenant_id, id, name, status, row_count, customer_count,
                                  sha256, uploaded_by, created_at, gate_report)
            VALUES ($1, $2, 'build probe', 'accepted', 0, 0, 'x', 'test', now(), '{}')
            """,
            tenant_id,
            probe.dataset_id,
        )
        await owner.execute(
            """
            INSERT INTO builds (tenant_id, id, dataset_id, status, started_at, started_by)
            VALUES ($1, $2, $3, 'running', now(), 'test')
            """,
            tenant_id,
            probe.build_id,
            probe.dataset_id,
        )
        await owner.execute(
            """
            INSERT INTO build_stages (tenant_id, build_id, seq, at, stage, status, summary,
                                      counts, detail)
            VALUES ($1, $2, 0, now(), 'dataset', 'ok', 'probe', '{}', '{}')
            """,
            tenant_id,
            probe.build_id,
        )
    return probe


@pytest.fixture
async def two_builds(owner_conn: asyncpg.Connection) -> AsyncIterator[tuple[Probe, Probe]]:
    probes = {ORCHARD_ID: await insert_build(owner_conn, ORCHARD_ID)}
    probes[HARBOR_ID] = await insert_build(owner_conn, HARBOR_ID)
    yield probes[ORCHARD_ID], probes[HARBOR_ID]
    for tenant_id, probe in probes.items():
        async with owner_conn.transaction():
            await owner_conn.execute(SET_TENANT, str(tenant_id))
            # Cascades to the build and its stages.
            await owner_conn.execute("DELETE FROM datasets WHERE id = $1", probe.dataset_id)


@pytest.mark.usefixtures("two_builds")
async def test_no_tenant_set_returns_no_rows(runtime_conn: asyncpg.Connection) -> None:
    for table in ("builds", "build_stages"):
        assert await runtime_conn.fetchval(f"SELECT count(*) FROM {table}") == 0, table  # noqa: S608


async def test_tenant_sees_only_its_own_builds_and_stages(
    runtime_conn: asyncpg.Connection, two_builds: tuple[Probe, Probe]
) -> None:
    orchard, harbor = two_builds
    async with runtime_conn.transaction():
        await runtime_conn.execute(SET_TENANT, str(ORCHARD_ID))
        for table, column in (("builds", "id"), ("build_stages", "build_id")):
            own = f"SELECT count(*) FROM {table} WHERE {column} = $1"  # noqa: S608
            assert await runtime_conn.fetchval(own, orchard.build_id) == 1, table
            assert await runtime_conn.fetchval(own, harbor.build_id) == 0, table
            other = f"SELECT count(*) FROM {table} WHERE tenant_id = $1"  # noqa: S608
            assert await runtime_conn.fetchval(other, HARBOR_ID) == 0, table
        assert (
            await runtime_conn.execute(
                "UPDATE builds SET status = 'failed' WHERE id = $1", harbor.build_id
            )
            == "UPDATE 0"
        )
        assert (
            await runtime_conn.execute(
                "DELETE FROM build_stages WHERE build_id = $1", harbor.build_id
            )
            == "DELETE 0"
        )
        assert (
            await runtime_conn.execute("DELETE FROM builds WHERE id = $1", harbor.build_id)
            == "DELETE 0"
        )


async def test_runtime_role_may_finish_its_own_build(
    runtime_conn: asyncpg.Connection, two_builds: tuple[Probe, Probe]
) -> None:
    orchard, _ = two_builds
    async with runtime_conn.transaction():
        await runtime_conn.execute(SET_TENANT, str(ORCHARD_ID))
        assert (
            await runtime_conn.execute(
                "UPDATE builds SET status = 'succeeded', finished_at = now() WHERE id = $1",
                orchard.build_id,
            )
            == "UPDATE 1"
        )


async def test_build_stages_are_append_only(
    runtime_conn: asyncpg.Connection, two_builds: tuple[Probe, Probe]
) -> None:
    orchard, _ = two_builds
    async with runtime_conn.transaction():
        await runtime_conn.execute(SET_TENANT, str(ORCHARD_ID))
        await runtime_conn.execute(
            """
            INSERT INTO build_stages (tenant_id, build_id, seq, at, stage, status, summary,
                                      counts, detail)
            VALUES ($1, $2, 1, now(), 'features', 'ok', 'probe', '{}', '{}')
            """,
            ORCHARD_ID,
            orchard.build_id,
        )
    with pytest.raises(asyncpg.InsufficientPrivilegeError, match="permission denied"):
        async with runtime_conn.transaction():
            await runtime_conn.execute(SET_TENANT, str(ORCHARD_ID))
            await runtime_conn.execute(
                "UPDATE build_stages SET summary = 'rewritten' WHERE build_id = $1",
                orchard.build_id,
            )


async def test_insert_with_another_tenants_id_fails_the_policy(
    runtime_conn: asyncpg.Connection, two_builds: tuple[Probe, Probe]
) -> None:
    _, harbor = two_builds
    with pytest.raises(asyncpg.InsufficientPrivilegeError, match="row-level security"):
        async with runtime_conn.transaction():
            await runtime_conn.execute(SET_TENANT, str(ORCHARD_ID))
            await runtime_conn.execute(
                """
                INSERT INTO builds (tenant_id, id, dataset_id, status, started_at, started_by)
                VALUES ($1, $2, $3, 'running', now(), 'test')
                """,
                HARBOR_ID,
                uuid.uuid4(),
                harbor.dataset_id,
            )
    with pytest.raises(asyncpg.InsufficientPrivilegeError, match="row-level security"):
        async with runtime_conn.transaction():
            await runtime_conn.execute(SET_TENANT, str(ORCHARD_ID))
            await runtime_conn.execute(
                """
                INSERT INTO build_stages (tenant_id, build_id, seq, at, stage, status, summary,
                                          counts, detail)
                VALUES ($1, $2, 9, now(), 'stored', 'ok', 'smuggled', '{}', '{}')
                """,
                HARBOR_ID,
                harbor.build_id,
            )


async def test_build_cannot_reference_another_tenants_dataset(
    runtime_conn: asyncpg.Connection, two_builds: tuple[Probe, Probe]
) -> None:
    _, harbor = two_builds
    with pytest.raises(asyncpg.ForeignKeyViolationError):
        async with runtime_conn.transaction():
            await runtime_conn.execute(SET_TENANT, str(ORCHARD_ID))
            await runtime_conn.execute(
                """
                INSERT INTO builds (tenant_id, id, dataset_id, status, started_at, started_by)
                VALUES ($1, $2, $3, 'running', now(), 'test')
                """,
                ORCHARD_ID,
                uuid.uuid4(),
                harbor.dataset_id,
            )
