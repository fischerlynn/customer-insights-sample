"""Uploads: accepted files store rows; rejected files store none; oversize gets 413."""

from __future__ import annotations

import asyncpg
import httpx
from support import (
    HARBOR_ID,
    DatabaseUrls,
    JwksServer,
    ScriptedProvider,
    TokenFactory,
    assert_problem,
    running_app,
    upload,
)

from insights_api.synth import csv_with_identifiers

SET_TENANT = "SELECT set_config('app.tenant_id', $1, true)"


async def stored_rows(conn: asyncpg.Connection, dataset_id: str) -> int:
    async with conn.transaction():
        await conn.execute(SET_TENANT, str(HARBOR_ID))
        count: int = await conn.fetchval(
            "SELECT count(*) FROM transactions WHERE dataset_id = $1::uuid", dataset_id
        )
    return count


async def test_accepted_file_stores_rows(
    api: httpx.AsyncClient,
    tokens: TokenFactory,
    demo_csv: dict[str, bytes],
    runtime_conn: asyncpg.Connection,
) -> None:
    response = await upload(api, tokens, "harbor-admin", "  Harbor bookings  ", demo_csv["harbor"])
    assert response.status_code == 201, response.text
    dataset = response.json()
    assert dataset["name"] == "Harbor bookings"
    assert dataset["status"] == "accepted"
    assert dataset["gate_report"]["accepted"] is True
    assert dataset["gate_report"]["provenance"]["tier"] == "computed"
    assert dataset["row_count"] == dataset["gate_report"]["row_count"] > 0
    assert 0 < dataset["customer_count"] <= dataset["row_count"]
    assert dataset["period_start"] <= dataset["period_end"]
    assert dataset["uploaded_by"] == "harbor-admin"
    assert len(dataset["sha256"]) == 64
    assert await stored_rows(runtime_conn, dataset["id"]) == dataset["row_count"]

    fetched = await api.get(
        f"/api/v1/datasets/{dataset['id']}", headers=tokens.headers("harbor-analyst")
    )
    assert fetched.json() == dataset


async def test_file_with_identifiers_is_recorded_as_rejected_without_rows(
    api: httpx.AsyncClient, tokens: TokenFactory, runtime_conn: asyncpg.Connection
) -> None:
    response = await upload(api, tokens, "harbor-admin", "with identifiers", csv_with_identifiers())
    assert response.status_code == 201, response.text
    dataset = response.json()
    assert dataset["status"] == "rejected"
    assert dataset["row_count"] == 0
    assert dataset["customer_count"] == 0
    assert dataset["period_start"] is None
    report = dataset["gate_report"]
    assert report["accepted"] is False
    assert any(check["severity"] == "error" for check in report["checks"])
    assert await stored_rows(runtime_conn, dataset["id"]) == 0

    built = await api.post(
        "/api/v1/profiles",
        headers=tokens.headers("harbor-admin"),
        json={"dataset_id": dataset["id"]},
    )
    assert_problem(built, 409)

    audit = (await api.get("/api/v1/admin/audit", headers=tokens.headers("harbor-admin"))).json()
    rejected = [e for e in audit["items"] if e["resource"] == f"dataset:{dataset['id']}"]
    assert [e["action"] for e in rejected] == ["dataset.rejected"]


async def test_missing_file_or_name_is_a_validation_error(
    api: httpx.AsyncClient, tokens: TokenFactory
) -> None:
    headers = tokens.headers("harbor-admin")
    no_file = await api.post("/api/v1/datasets", headers=headers, data={"name": "x"})
    body = assert_problem(no_file, 422)
    assert {"field": "file", "message": "Field required"} in body["errors"]
    blank_name = await api.post(
        "/api/v1/datasets", headers=headers, data={"name": "   "}, files={"file": ("a.csv", b"x")}
    )
    assert {e["field"] for e in assert_problem(blank_name, 422)["errors"]} == {"name"}


async def test_oversize_upload_gets_413(
    migrated: DatabaseUrls,
    jwks_server: JwksServer,
    scripted_provider: ScriptedProvider,
    tokens: TokenFactory,
) -> None:
    limit = 1024
    async with running_app(migrated, jwks_server, scripted_provider, max_upload_bytes=limit) as (
        _,
        client,
    ):
        # Just over the file limit: passes the body limit, refused by the endpoint.
        slightly_over = await upload(client, tokens, "harbor-admin", "big", b"x" * (limit + 1))
        assert_problem(slightly_over, 413)
        # Far over: refused from Content-Length before the body is read.
        far_over = await upload(client, tokens, "harbor-admin", "huge", b"x" * (limit + 200_000))
        assert_problem(far_over, 413)
