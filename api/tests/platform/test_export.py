"""Admin export of a dataset as the CSV the upload accepts."""

from __future__ import annotations

import csv
import io
from collections import Counter
from typing import Any

import asyncpg
import httpx
from support import HARBOR_ID, ORCHARD_ID, TokenFactory, World, assert_problem, upload

from insights_api.contracts import REQUIRED_COLUMNS
from insights_api.synth import csv_with_identifiers

SET_TENANT = "SELECT set_config('app.tenant_id', $1, true)"


def _export_path(dataset_id: str) -> str:
    return f"/api/v1/datasets/{dataset_id}/export"


def _rows(data: bytes) -> tuple[list[str], Counter[tuple[str, ...]]]:
    reader = csv.reader(io.StringIO(data.decode("utf-8")))
    header = next(reader)
    return header, Counter(tuple(row) for row in reader)


async def _export_entries(owner_conn: asyncpg.Connection, tenant_id: Any) -> int:
    async with owner_conn.transaction():
        await owner_conn.execute(SET_TENANT, str(tenant_id))
        count: int = await owner_conn.fetchval(
            "SELECT count(*) FROM audit_log WHERE tenant_id = $1 AND action = 'dataset.exported'",
            tenant_id,
        )
    return count


async def test_an_analyst_cannot_export(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World
) -> None:
    response = await api.get(
        _export_path(world.orchard_dataset["id"]), headers=tokens.headers("orchard-analyst")
    )
    assert_problem(response, 403)


async def test_another_tenants_dataset_is_not_found_and_not_audited(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World, owner_conn: asyncpg.Connection
) -> None:
    before = (
        await _export_entries(owner_conn, ORCHARD_ID),
        await _export_entries(owner_conn, HARBOR_ID),
    )
    response = await api.get(
        _export_path(world.harbor_dataset["id"]), headers=tokens.headers("orchard-admin")
    )
    assert_problem(response, 404)
    after = (
        await _export_entries(owner_conn, ORCHARD_ID),
        await _export_entries(owner_conn, HARBOR_ID),
    )
    assert after == before


async def test_a_rejected_dataset_is_a_conflict(
    api: httpx.AsyncClient, tokens: TokenFactory
) -> None:
    uploaded = await upload(api, tokens, "harbor-admin", "export probe", csv_with_identifiers())
    assert uploaded.status_code == 201, uploaded.text
    assert uploaded.json()["status"] == "rejected"
    response = await api.get(
        _export_path(uploaded.json()["id"]), headers=tokens.headers("harbor-admin")
    )
    assert_problem(response, 409)


async def test_export_round_trips_through_the_privacy_gate(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World, demo_csv: dict[str, bytes]
) -> None:
    headers = tokens.headers("orchard-admin")
    dataset = world.orchard_dataset
    response = await api.get(_export_path(dataset["id"]), headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    disposition = response.headers["content-disposition"]
    assert disposition == 'attachment; filename="orchard-shared.csv"'

    header, rows = _rows(response.content)
    assert header == list(REQUIRED_COLUMNS)
    assert rows.total() == dataset["row_count"]
    assert rows == _rows(demo_csv["orchard"])[1]
    ordered = [line.split(",")[:2] for line in response.text.splitlines()[1:]]
    assert ordered == sorted(ordered)

    # The audit entry was written, with the row count.
    audit = (await api.get("/api/v1/admin/audit", headers=headers)).json()["items"]
    exported = [e for e in audit if e["action"] == "dataset.exported"]
    assert exported, audit
    assert exported[0]["resource"] == f"dataset:{dataset['id']}"
    assert exported[0]["detail"] == {"dataset_id": dataset["id"], "rows": dataset["row_count"]}

    again = await upload(api, tokens, "orchard-admin", "orchard re-upload", response.content)
    assert again.status_code == 201, again.text
    reuploaded = again.json()
    assert reuploaded["status"] == "accepted"
    assert reuploaded["gate_report"]["accepted"] is True
    assert reuploaded["row_count"] == dataset["row_count"]
    assert reuploaded["customer_count"] == dataset["customer_count"]

    second = await api.get(_export_path(reuploaded["id"]), headers=headers)
    assert second.status_code == 200, second.text
    assert _rows(second.content)[1] == rows
    assert second.content == response.content
