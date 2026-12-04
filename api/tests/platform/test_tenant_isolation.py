"""Through the API, one tenant never sees another's data, and gets 404 (not 403) for its ids."""

from __future__ import annotations

import httpx
import pytest
from support import TokenFactory, World, assert_problem


@pytest.fixture
def orchard(tokens: TokenFactory) -> dict[str, str]:
    return tokens.headers("orchard-admin")


async def test_other_tenants_dataset_is_not_found(
    api: httpx.AsyncClient, world: World, orchard: dict[str, str]
) -> None:
    response = await api.get(f"/api/v1/datasets/{world.harbor_dataset['id']}", headers=orchard)
    assert_problem(response, 404)


async def test_other_tenants_profile_is_not_found(
    api: httpx.AsyncClient, world: World, orchard: dict[str, str]
) -> None:
    profile_id = world.harbor_profile["id"]
    assert_problem(await api.get(f"/api/v1/profiles/{profile_id}", headers=orchard), 404)
    assert_problem(await api.post(f"/api/v1/profiles/{profile_id}/publish", headers=orchard), 404)
    assert_problem(
        await api.get("/api/v1/customers", headers=orchard, params={"profile_id": profile_id}),
        404,
    )


async def test_cannot_build_from_other_tenants_dataset(
    api: httpx.AsyncClient, world: World, orchard: dict[str, str]
) -> None:
    response = await api.post(
        "/api/v1/profiles", headers=orchard, json={"dataset_id": world.harbor_dataset["id"]}
    )
    assert_problem(response, 404)


async def test_other_tenants_customer_is_not_found(
    api: httpx.AsyncClient, world: World, orchard: dict[str, str]
) -> None:
    ref = world.harbor_customer
    assert_problem(await api.get(f"/api/v1/customers/{ref}", headers=orchard), 404)
    assert_problem(
        await api.get(
            f"/api/v1/customers/{ref}",
            headers=orchard,
            params={"profile_id": world.harbor_profile["id"]},
        ),
        404,
    )


async def test_lists_return_only_own_rows(
    api: httpx.AsyncClient, world: World, orchard: dict[str, str]
) -> None:
    datasets = (await api.get("/api/v1/datasets", headers=orchard)).json()["items"]
    dataset_ids = {d["id"] for d in datasets}
    assert world.orchard_dataset["id"] in dataset_ids
    assert world.harbor_dataset["id"] not in dataset_ids

    profiles = (await api.get("/api/v1/profiles", headers=orchard)).json()["items"]
    profile_ids = {p["id"] for p in profiles}
    assert world.orchard_profile["id"] in profile_ids
    assert world.harbor_profile["id"] not in profile_ids

    audit = (await api.get("/api/v1/admin/audit", headers=orchard)).json()["items"]
    harbor_resources = {
        f"dataset:{world.harbor_dataset['id']}",
        f"profile:{world.harbor_profile['id']}",
    }
    assert audit and not harbor_resources & {e["resource"] for e in audit}


async def test_customer_search_stays_inside_the_tenant(
    api: httpx.AsyncClient, world: World, orchard: dict[str, str]
) -> None:
    response = await api.get(
        "/api/v1/customers",
        headers=orchard,
        params={"profile_id": world.orchard_profile["id"], "q": world.harbor_customer},
    )
    assert response.status_code == 200
    assert world.harbor_customer not in {c["customer_ref"] for c in response.json()["items"]}
