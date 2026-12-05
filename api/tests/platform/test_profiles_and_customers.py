"""Profile and customer endpoints: shapes, suppression, publishing, filters."""

from __future__ import annotations

from typing import Any

import asyncpg
import httpx
import pytest
from support import ORCHARD_ID, TokenFactory, World, assert_problem, build

PROFILE_SUMMARY_FIELDS = {
    "id",
    "dataset_id",
    "dataset_name",
    "status",
    "created_at",
    "created_by",
    "published_at",
    "published_by",
    "holdout_passed",
    "promising_method",
}
PROFILE_DETAIL_FIELDS = PROFILE_SUMMARY_FIELDS | {
    "windows",
    "cohort",
    "traits",
    "holdout",
    "promising",
    "narrative",
    "evidence",
    "build_id",
}
CUSTOMER_SUMMARY_FIELDS = {
    "customer_ref",
    "segments",
    "orders",
    "total_spend_cents",
    "last_purchase_at",
    "promising_score",
    "matched_traits",
}


def test_profile_detail_shape(world: World) -> None:
    profile = world.orchard_profile
    assert set(profile) == PROFILE_DETAIL_FIELDS
    assert profile["status"] == "validated"
    assert profile["holdout_passed"] is True
    assert set(profile["windows"]) == {"observation_start", "cutoff", "holdout_end"}
    assert profile["holdout"]["metric"] == "lift"
    assert set(profile["promising"]["baseline"]) == {"name", "precision_at_k"}
    assert set(profile["promising"]["challenger"]) == {"name", "precision_at_k", "brier"}
    evidence_ids = {e["id"] for e in profile["evidence"]}
    referenced = {
        profile["cohort"]["evidence_id"],
        profile["holdout"]["evidence_id"],
        profile["promising"]["evidence_id"],
        *(t["evidence_id"] for t in profile["traits"]),
    }
    assert referenced <= evidence_ids
    expected_tier = "learned" if profile["promising_method"] == "learned" else "computed"
    assert profile["promising"]["provenance"]["tier"] == expected_tier


def test_suppressed_evidence_shows_no_numbers(world: World) -> None:
    profiles = (world.orchard_profile, world.harbor_profile)
    suppressed_evidence = [e for p in profiles for e in p["evidence"] if e["suppressed"]]
    suppressed_traits = [t for p in profiles for t in p["traits"] if t["suppressed"]]
    assert suppressed_evidence and suppressed_traits, "demo data should include a suppressed trait"
    for evidence in suppressed_evidence:
        assert evidence["values"] == {} and evidence["n"] is None
    for trait in suppressed_traits:
        assert all(
            trait[name] is None
            for name in ("share_valuable", "share_all", "lift", "n_valuable", "n_all")
        )


async def test_profile_list_is_newest_first(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World
) -> None:
    items = (await api.get("/api/v1/profiles", headers=tokens.headers("orchard-analyst"))).json()[
        "items"
    ]
    assert all(set(item) == PROFILE_SUMMARY_FIELDS for item in items)
    created = [item["created_at"] for item in items]
    assert created == sorted(created, reverse=True)


async def test_publish_only_from_validated(
    api: httpx.AsyncClient,
    tokens: TokenFactory,
    world: World,
    owner_conn: asyncpg.Connection,
) -> None:
    built = await build(api, tokens, "orchard-analyst", world.orchard_dataset["id"])
    profile = built.json()
    assert profile["status"] == "validated"
    admin = tokens.headers("orchard-admin")
    path = f"/api/v1/profiles/{profile['id']}/publish"

    published = await api.post(path, headers=admin)
    assert published.status_code == 200, published.text
    body = published.json()
    assert body["status"] == "published"
    assert body["published_by"] == "orchard-admin"
    assert body["published_at"] is not None
    assert_problem(await api.post(path, headers=admin), 409)

    failed = (await build(api, tokens, "orchard-analyst", world.orchard_dataset["id"])).json()
    async with owner_conn.transaction():
        await owner_conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(ORCHARD_ID))
        await owner_conn.execute(
            "UPDATE profiles SET status = 'failed_validation' WHERE id = $1::uuid", failed["id"]
        )
    assert_problem(await api.post(f"/api/v1/profiles/{failed['id']}/publish", headers=admin), 409)

    customers = (await api.get("/api/v1/customers", headers=admin)).json()
    assert customers["profile_id"] == profile["id"]  # newest published is the default


async def test_customer_list_filters_and_paging(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World
) -> None:
    headers = tokens.headers("orchard-analyst")
    params: dict[str, Any] = {"profile_id": world.orchard_profile["id"], "limit": 5}
    page = (await api.get("/api/v1/customers", headers=headers, params=params)).json()
    assert set(page) == {"items", "total", "limit", "offset", "profile_id"}
    assert page["limit"] == 5 and page["offset"] == 0 and len(page["items"]) == 5
    assert all(set(item) == CUSTOMER_SUMMARY_FIELDS for item in page["items"])
    spend = [item["total_spend_cents"] for item in page["items"]]
    assert spend == sorted(spend, reverse=True)

    valuable = (
        await api.get(
            "/api/v1/customers", headers=headers, params={**params, "segment": "valuable"}
        )
    ).json()
    assert 0 < valuable["total"] < page["total"]
    assert all("valuable" in item["segments"] for item in valuable["items"])

    ref = world.orchard_customer
    found = (
        await api.get(
            "/api/v1/customers", headers=headers, params={**params, "q": ref[2:8].upper()}
        )
    ).json()
    assert ref in {item["customer_ref"] for item in found["items"]}

    wildcard = (
        await api.get("/api/v1/customers", headers=headers, params={**params, "q": "%"})
    ).json()
    assert wildcard["total"] == 0


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"offset": -1}, {"segment": "x"}])
async def test_customer_list_validation(
    api: httpx.AsyncClient, tokens: TokenFactory, params: dict[str, Any]
) -> None:
    response = await api.get(
        "/api/v1/customers", headers=tokens.headers("orchard-analyst"), params=params
    )
    assert assert_problem(response, 422)["errors"]


async def test_customer_detail(api: httpx.AsyncClient, tokens: TokenFactory, world: World) -> None:
    response = await api.get(
        f"/api/v1/customers/{world.orchard_customer}",
        headers=tokens.headers("orchard-analyst"),
        params={"profile_id": world.orchard_profile["id"]},
    )
    assert response.status_code == 200, response.text
    customer = response.json()
    assert set(customer) == CUSTOMER_SUMMARY_FIELDS | {
        "profile_id",
        "first_purchase_at",
        "features",
        "insight",
        "promising",
        "transactions",
    }
    insight = customer["insight"]
    assert 0 <= insight["score"] <= 100
    assert insight["band"] in {"low", "medium", "high"}
    cited = {e["id"] for e in insight["cited_evidence"]}
    profile_evidence = {e["id"] for e in world.orchard_profile["evidence"]}
    assert cited <= profile_evidence
    for claim in insight["claims"]:
        assert set(claim["evidence_ids"]) <= cited
    assert customer["promising"]["method"] == world.orchard_profile["promising_method"]
    assert 0 < len(customer["transactions"]) <= 50
    times = [t["occurred_at"] for t in customer["transactions"]]
    assert times == sorted(times, reverse=True)

    unknown = await api.get(
        "/api/v1/customers/c_does_not_exist", headers=tokens.headers("orchard-analyst")
    )
    assert_problem(unknown, 404)
