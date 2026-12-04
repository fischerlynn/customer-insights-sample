"""Analysts get 403 on every admin endpoint; admins (who imply analyst) succeed."""

from __future__ import annotations

import httpx
import pytest
from support import TokenFactory, World, assert_problem


def admin_requests(world: World) -> list[tuple[str, str, dict[str, object]]]:
    return [
        ("POST", "/api/v1/datasets", {"data": {"name": "x"}, "files": {"file": ("a.csv", b"x")}}),
        ("POST", f"/api/v1/profiles/{world.orchard_profile['id']}/publish", {}),
        ("GET", "/api/v1/admin/audit", {}),
        ("GET", "/api/v1/admin/audit/verify", {}),
    ]


async def test_analyst_is_forbidden_on_admin_endpoints(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World
) -> None:
    for method, path, kwargs in admin_requests(world):
        response = await api.request(
            method, path, headers=tokens.headers("orchard-analyst"), **kwargs
        )
        body = assert_problem(response, 403)
        assert "admin" in body["detail"], path


@pytest.mark.parametrize("path", ["/api/v1/admin/audit", "/api/v1/admin/audit/verify"])
async def test_admin_can_read_the_audit_trail(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World, path: str
) -> None:
    response = await api.get(path, headers=tokens.headers("orchard-admin"))
    assert response.status_code == 200, response.text


async def test_admin_can_do_everything_an_analyst_can(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World
) -> None:
    headers = tokens.headers("orchard-admin")
    for path in (
        "/api/v1/me",
        "/api/v1/datasets",
        "/api/v1/profiles",
        f"/api/v1/profiles/{world.orchard_profile['id']}",
        "/api/v1/customers",
        f"/api/v1/customers/{world.orchard_customer}",
    ):
        response = await api.get(path, headers=headers)
        assert response.status_code == 200, (path, response.text)
