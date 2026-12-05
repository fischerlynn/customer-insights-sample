"""The stored build record and its live stream (GET /builds/{id}, GET /builds/{id}/events)."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

import asyncpg
import httpx
import pytest
from support import HARBOR_ID, TokenFactory, World, assert_problem, upload

from insights_api.services import builds
from insights_api.synth import csv_with_identifiers

STAGES = [
    "dataset",
    "features",
    "cohort",
    "traits",
    "holdout",
    "model_vs_rule",
    "narrative",
    "stored",
]


async def build_with_id(
    api: httpx.AsyncClient, tokens: TokenFactory, user: str, dataset_id: str, build_id: str
) -> httpx.Response:
    return await api.post(
        "/api/v1/profiles",
        headers=tokens.headers(user),
        json={"dataset_id": dataset_id, "build_id": build_id},
    )


def parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in text.split("\n\n"):
        lines = [line for line in block.splitlines() if line and not line.startswith(":")]
        if not lines:
            continue
        fields = dict(line.split(": ", 1) for line in lines)
        events.append((fields["event"], json.loads(fields["data"])))
    return events


@pytest.fixture
def quick_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(builds, "STREAM_WAIT_FOR_BUILD_SECONDS", 0.3)
    monkeypatch.setattr(builds, "STREAM_POLL_SECONDS", 0.05)


@pytest.fixture
async def harbor_build(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World
) -> tuple[str, dict[str, Any]]:
    build_id = str(uuid.uuid4())
    built = await build_with_id(api, tokens, "harbor-analyst", world.harbor_dataset["id"], build_id)
    assert built.status_code == 201, built.text
    return build_id, built.json()


async def test_a_build_stores_every_stage_with_its_counts(
    api: httpx.AsyncClient,
    tokens: TokenFactory,
    world: World,
    harbor_build: tuple[str, dict[str, Any]],
    owner_conn: asyncpg.Connection,
) -> None:
    build_id, profile = harbor_build
    assert profile["build_id"] == build_id
    response = await api.get(f"/api/v1/builds/{build_id}", headers=tokens.headers("harbor-admin"))
    assert response.status_code == 200, response.text
    record = response.json()

    assert record["id"] == build_id
    assert record["status"] == "succeeded" and record["error"] is None
    assert record["profile_id"] == profile["id"]
    assert record["dataset_id"] == world.harbor_dataset["id"]
    assert record["started_by"] == "harbor-analyst" and record["finished_at"] is not None
    assert record["decision_calls"] == 0  # the deterministic decision model consults no model
    stages = {s["stage"]: s for s in record["stages"]}
    assert [s["stage"] for s in record["stages"]] == STAGES
    assert [s["seq"] for s in record["stages"]] == list(range(len(STAGES)))
    assert all(s["status"] == "ok" for s in record["stages"])

    dataset = world.harbor_dataset
    gate = dataset["gate_report"]
    counts = stages["dataset"]["counts"]
    assert counts["rows"] == dataset["row_count"]
    assert counts["customers"] == dataset["customer_count"]
    assert counts["gate_rows_checked"] == gate["row_count"]
    assert counts["gate_findings"] == len(gate["checks"])
    assert counts["gate_accepted"] is True

    cohort = profile["cohort"]
    assert stages["features"]["counts"]["customers_profiled"] == cohort["total_customers"]
    assert stages["cohort"]["counts"]["valuable_customers"] == cohort["valuable_customers"]

    traits = stages["traits"]["counts"]
    suppressed = sum(1 for t in profile["traits"] if t["suppressed"])
    assert traits["tested"] == len(profile["traits"])
    assert traits["suppressed_small_groups"] == suppressed >= 1
    assert traits["kept"] == len(profile["traits"]) - suppressed
    assert traits["min_group_size"] == 10

    holdout = stages["holdout"]["counts"]
    assert holdout["passed"] is profile["holdout"]["passed"]
    assert holdout["lift"] == profile["holdout"]["value"]

    versus = stages["model_vs_rule"]["counts"]
    assert versus["method"] == profile["promising_method"]
    assert versus["model_score"] == profile["promising"]["challenger"]["precision_at_k"]
    assert versus["rule_score"] == profile["promising"]["baseline"]["precision_at_k"]
    assert versus["required_margin"] == pytest.approx(0.10)

    narrative = stages["narrative"]["detail"]
    claims = profile["narrative"]["claims"]
    assert [s["text"] for s in narrative["sentences"]] == [c["text"] for c in claims]
    for sentence in narrative["sentences"]:
        assert [c["name"] for c in sentence["checks"]] == [
            "shape",
            "citations_exist",
            "numbers_match",
            "claims_supported",
        ]
        assert all(c["passed"] is True for c in sentence["checks"])
        assert sentence["decision_score"] is None
    assert stages["narrative"]["counts"]["sentences"] == len(claims)

    stored = stages["stored"]["counts"]
    assert stored["profile_id"] == profile["id"]
    assert stored["profile_status"] == profile["status"]

    async with owner_conn.transaction():
        await owner_conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(HARBOR_ID))
        detail = await owner_conn.fetchval(
            "SELECT detail FROM audit_log WHERE action = 'profile.built' AND resource = $1",
            f"profile:{profile['id']}",
        )
    audit_detail = json.loads(detail) if isinstance(detail, str) else detail
    assert audit_detail["decision_calls"] == 0
    assert audit_detail["build_id"] == build_id

    reread = await api.get(
        f"/api/v1/profiles/{profile['id']}", headers=tokens.headers("harbor-analyst")
    )
    assert reread.json()["build_id"] == build_id


@pytest.mark.usefixtures("quick_stream")
async def test_the_stream_replays_the_backlog_and_ends_with_done(
    api: httpx.AsyncClient, tokens: TokenFactory, harbor_build: tuple[str, dict[str, Any]]
) -> None:
    build_id, profile = harbor_build
    response = await api.get(
        f"/api/v1/builds/{build_id}/events", headers=tokens.headers("harbor-analyst")
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-accel-buffering"] == "no"

    events = parse_sse(response.text)
    names = [name for name, _ in events]
    assert names == ["stage"] * len(STAGES) + ["done"]
    assert [data["stage"] for _, data in events[:-1]] == STAGES
    assert [data["seq"] for _, data in events[:-1]] == list(range(len(STAGES)))
    assert events[-1][1] == {"status": "succeeded", "profile_id": profile["id"], "error": None}


@pytest.mark.usefixtures("quick_stream")
async def test_a_subscriber_that_arrives_first_sees_the_whole_build(
    api: httpx.AsyncClient,
    tokens: TokenFactory,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(builds, "STREAM_WAIT_FOR_BUILD_SECONDS", 20.0)
    build_id = str(uuid.uuid4())
    stream = asyncio.create_task(
        api.get(f"/api/v1/builds/{build_id}/events", headers=tokens.headers("harbor-admin"))
    )
    await asyncio.sleep(0.2)
    built = await build_with_id(api, tokens, "harbor-admin", world.harbor_dataset["id"], build_id)
    assert built.status_code == 201, built.text
    response = await asyncio.wait_for(stream, timeout=30)
    assert response.status_code == 200, response.text
    events = parse_sse(response.text)
    assert [data.get("stage") for name, data in events if name == "stage"] == STAGES
    done = {"status": "succeeded", "profile_id": built.json()["id"], "error": None}
    assert events[-1] == ("done", done)


@pytest.mark.usefixtures("quick_stream")
async def test_another_tenant_gets_404_from_both_endpoints(
    api: httpx.AsyncClient, tokens: TokenFactory, harbor_build: tuple[str, dict[str, Any]]
) -> None:
    build_id, _ = harbor_build
    outsider = tokens.headers("orchard-admin")
    assert_problem(await api.get(f"/api/v1/builds/{build_id}", headers=outsider), 404)
    assert_problem(await api.get(f"/api/v1/builds/{build_id}/events", headers=outsider), 404)
    unknown = uuid.uuid4()
    assert_problem(
        await api.get(f"/api/v1/builds/{unknown}", headers=tokens.headers("harbor-admin")), 404
    )


async def test_a_duplicate_client_build_id_is_refused(
    api: httpx.AsyncClient,
    tokens: TokenFactory,
    world: World,
    harbor_build: tuple[str, dict[str, Any]],
) -> None:
    build_id, profile = harbor_build
    again = await build_with_id(api, tokens, "harbor-analyst", world.harbor_dataset["id"], build_id)
    assert_problem(again, 409)
    record = (
        await api.get(f"/api/v1/builds/{build_id}", headers=tokens.headers("harbor-analyst"))
    ).json()
    assert record["profile_id"] == profile["id"] and len(record["stages"]) == len(STAGES)


async def test_a_failing_build_is_recorded_failed_with_a_short_error(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World
) -> None:
    rejected = await upload(
        api, tokens, "harbor-admin", "harbor identifiers", csv_with_identifiers("harbor")
    )
    assert rejected.status_code == 201, rejected.text
    assert rejected.json()["status"] == "rejected"
    build_id = str(uuid.uuid4())
    refused = await build_with_id(api, tokens, "harbor-admin", rejected.json()["id"], build_id)
    assert_problem(refused, 409)

    record = (
        await api.get(f"/api/v1/builds/{build_id}", headers=tokens.headers("harbor-admin"))
    ).json()
    assert record["status"] == "failed" and record["profile_id"] is None
    assert record["error"] == "A profile can only be built from an accepted dataset."
    assert [(s["stage"], s["status"]) for s in record["stages"]] == [("dataset", "failed")]
