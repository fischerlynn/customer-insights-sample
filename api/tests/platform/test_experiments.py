"""The experiment files through the real API: served, uploaded, built, and they behave as stated.

Each file is downloaded from ``GET /samples/{name}.csv`` (the same bytes as
``samples/``) and pushed through the normal upload and profile build path.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from support import TokenFactory, assert_problem, build, upload

from insights_api.synth.experiments import (
    PLANTED_FACTOR,
    PLANTED_TRAIT_KEY,
    PLANTED_TRAIT_LABEL,
    SAMPLE_NAMES,
    sample_csv,
)

# The planting fixes group sizes exactly, so only rounding separates the
# measured lift from the planted factor (about 3.0 +/- 0.01 in practice).
LIFT_TOLERANCE = 0.1


async def download(api: httpx.AsyncClient, tokens: TokenFactory, name: str) -> bytes:
    response = await api.get(f"/api/v1/samples/{name}.csv", headers=tokens.headers("orchard-admin"))
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert f'filename="{name}.csv"' in response.headers["content-disposition"]
    return response.content


async def upload_and_build(
    api: httpx.AsyncClient, tokens: TokenFactory, name: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    uploaded = await upload(
        api, tokens, "orchard-admin", f"experiment {name}", await download(api, tokens, name)
    )
    assert uploaded.status_code == 201, uploaded.text
    dataset: dict[str, Any] = uploaded.json()
    assert dataset["status"] == "accepted", dataset["gate_report"]
    built = await build(api, tokens, "orchard-admin", dataset["id"])
    assert built.status_code == 201, built.text
    profile: dict[str, Any] = built.json()
    return dataset, profile


async def test_samples_are_listed_and_served_from_the_generator(
    api: httpx.AsyncClient, tokens: TokenFactory
) -> None:
    listed = await api.get("/api/v1/samples", headers=tokens.headers("harbor-analyst"))
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert [item["name"] for item in items] == list(SAMPLE_NAMES)
    assert all(item["title"] and item["description"] and item["expected"] for item in items)

    served = await api.get(
        "/api/v1/samples/contains-identifiers.csv", headers=tokens.headers("harbor-analyst")
    )
    assert served.content == sample_csv("contains-identifiers")


@pytest.mark.parametrize("path", ["/api/v1/samples", "/api/v1/samples/clean-sample.csv"])
async def test_samples_need_sign_in(api: httpx.AsyncClient, path: str) -> None:
    assert_problem(await api.get(path), 401)


async def test_unknown_sample_is_not_served(api: httpx.AsyncClient, tokens: TokenFactory) -> None:
    response = await api.get("/api/v1/samples/customers.csv", headers=tokens.headers())
    assert_problem(response, 422)


async def test_planted_trait_is_found_with_the_planted_lift(
    api: httpx.AsyncClient, tokens: TokenFactory
) -> None:
    _, profile = await upload_and_build(api, tokens, "planted-trait")
    trait = next(t for t in profile["traits"] if t["key"] == PLANTED_TRAIT_KEY)
    assert trait["label"] == PLANTED_TRAIT_LABEL
    assert trait["suppressed"] is False
    assert trait["lift"] == pytest.approx(PLANTED_FACTOR, abs=LIFT_TOLERANCE)


async def test_shuffled_history_is_accepted_and_fails_the_holdout(
    api: httpx.AsyncClient, tokens: TokenFactory
) -> None:
    _, profile = await upload_and_build(api, tokens, "shuffled-history")
    assert profile["holdout_passed"] is False
    assert profile["holdout"]["passed"] is False
    assert profile["status"] == "failed_validation"


async def test_contains_identifiers_is_rejected_by_the_privacy_gate(
    api: httpx.AsyncClient, tokens: TokenFactory
) -> None:
    data = await download(api, tokens, "contains-identifiers")
    uploaded = await upload(api, tokens, "orchard-admin", "experiment identifiers", data)
    assert uploaded.status_code == 201, uploaded.text
    dataset = uploaded.json()
    assert dataset["status"] == "rejected"
    assert dataset["row_count"] == 0
    assert any(check["severity"] == "error" for check in dataset["gate_report"]["checks"])
    built = await build(api, tokens, "orchard-admin", dataset["id"])
    assert_problem(built, 409)
