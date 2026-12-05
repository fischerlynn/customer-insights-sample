"""The authorization code + PKCE flow, end to end, plus the ways it must refuse."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest

from dev_issuer.users import DEMO_USERS, HARBOR_TENANT_ID, ORCHARD_TENANT_ID

from .conftest import ISSUER, REDIRECT_URI, FakeClock, Pkce


def authorize_params(pkce: Pkce, **overrides: str) -> dict[str, str]:
    params = {
        "response_type": "code",
        "client_id": "insights-web",
        "redirect_uri": REDIRECT_URI,
        "scope": "openid profile",
        "state": "state-123",
        "nonce": "nonce-456",
        "code_challenge": pkce.challenge,
        "code_challenge_method": "S256",
    }
    params.update(overrides)
    return params


async def get_code(client: httpx.AsyncClient, pkce: Pkce, username: str = "orchard-analyst") -> str:
    """Drive the picker the way a browser would: GET the page, POST the chosen user."""
    params = authorize_params(pkce)
    page = await client.get("/authorize", params=params)
    assert page.status_code == 200
    assert f'data-testid="demo-user-{username}"' in page.text
    response = await client.post("/authorize", data={**params, "username": username})
    assert response.status_code == 303
    location = urlsplit(response.headers["location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == REDIRECT_URI
    query = parse_qs(location.query)
    assert query["state"] == ["state-123"]
    return query["code"][0]


async def exchange(
    client: httpx.AsyncClient, code: str, verifier: str, **overrides: str
) -> httpx.Response:
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
        "client_id": "insights-web",
        "code_verifier": verifier,
    }
    data.update(overrides)
    return await client.post("/token", data=data)


async def verify(client: httpx.AsyncClient, token: str, audience: str) -> dict[str, Any]:
    """Verify only against what the issuer publishes, as a relying party would."""
    jwks = (await client.get("/.well-known/jwks.json")).json()
    kid = jwt.get_unverified_header(token)["kid"]
    jwk = next(k for k in jwks["keys"] if k["kid"] == kid)
    claims: dict[str, Any] = jwt.decode(
        token,
        key=jwt.PyJWK(jwk).key,
        algorithms=["RS256"],
        audience=audience,
        issuer=ISSUER,
        options={"require": ["iss", "sub", "aud", "iat", "exp"]},
    )
    return claims


async def test_code_flow_with_pkce_issues_verifiable_tokens(
    client: httpx.AsyncClient, pkce: Pkce
) -> None:
    code = await get_code(client, pkce, "harbor-admin")
    response = await exchange(client, code, pkce.verifier)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 3600

    access = await verify(client, body["access_token"], "insights-api")
    assert access["sub"] == "harbor-admin"
    assert access["tenant_id"] == HARBOR_TENANT_ID
    assert access["roles"] == ["admin"]
    assert access["name"] == "Harbor Admin"
    assert access["email"] == "harbor-admin@demo.example"
    assert access["exp"] - access["iat"] == 3600

    id_token = await verify(client, body["id_token"], "insights-web")
    assert id_token["sub"] == "harbor-admin"
    assert id_token["nonce"] == "nonce-456"
    assert id_token["email"] == "harbor-admin@demo.example"


async def test_wrong_verifier_is_rejected(client: httpx.AsyncClient, pkce: Pkce) -> None:
    code = await get_code(client, pkce)
    response = await exchange(client, code, "x" * 64)
    assert response.status_code == 400
    assert response.json()["error"] == "invalid_grant"


async def test_code_cannot_be_reused(client: httpx.AsyncClient, pkce: Pkce) -> None:
    code = await get_code(client, pkce)
    assert (await exchange(client, code, pkce.verifier)).status_code == 200
    replay = await exchange(client, code, pkce.verifier)
    assert replay.status_code == 400
    assert replay.json()["error"] == "invalid_grant"


async def test_code_is_burned_by_a_failed_attempt(client: httpx.AsyncClient, pkce: Pkce) -> None:
    code = await get_code(client, pkce)
    assert (await exchange(client, code, "y" * 64)).status_code == 400
    assert (await exchange(client, code, pkce.verifier)).status_code == 400


async def test_expired_code_is_rejected(
    client: httpx.AsyncClient, pkce: Pkce, clock: FakeClock
) -> None:
    code = await get_code(client, pkce)
    clock.now += 61
    assert (await exchange(client, code, pkce.verifier)).json()["error"] == "invalid_grant"


async def test_redirect_uri_must_match_the_authorization_request(
    client: httpx.AsyncClient, pkce: Pkce
) -> None:
    code = await get_code(client, pkce)
    response = await exchange(
        client, code, pkce.verifier, redirect_uri="http://localhost:5173/auth/callback"
    )
    assert response.json()["error"] == "invalid_grant"


@pytest.mark.parametrize(
    "redirect_uri",
    [
        "http://evil.example/auth/callback",
        "http://localhost:8090/somewhere-else",
        "http://localhost:8090/auth/callback/../../steal",
        "http://localhost:9999/auth/callback",
    ],
)
async def test_unlisted_redirect_uri_is_rejected_without_redirecting(
    client: httpx.AsyncClient, pkce: Pkce, redirect_uri: str
) -> None:
    params = authorize_params(pkce, redirect_uri=redirect_uri)
    for response in (
        await client.get("/authorize", params=params),
        await client.post("/authorize", data={**params, "username": "orchard-admin"}),
    ):
        assert response.status_code == 400
        assert "location" not in response.headers


@pytest.mark.parametrize(
    ("override", "error"),
    [
        ({"code_challenge_method": "plain"}, "invalid_request"),
        ({"code_challenge": ""}, "invalid_request"),
        ({"response_type": "token"}, "unsupported_response_type"),
        ({"scope": "profile"}, "invalid_scope"),
    ],
)
async def test_invalid_requests_go_back_to_the_client_with_state(
    client: httpx.AsyncClient, pkce: Pkce, override: dict[str, str], error: str
) -> None:
    response = await client.get("/authorize", params=authorize_params(pkce, **override))
    assert response.status_code == 303
    query = parse_qs(urlsplit(response.headers["location"]).query)
    assert query["error"] == [error]
    assert query["state"] == ["state-123"]


async def test_picker_lists_every_demo_user_and_warns(
    client: httpx.AsyncClient, pkce: Pkce
) -> None:
    page = await client.get("/authorize", params=authorize_params(pkce))
    for username in DEMO_USERS:
        assert f'data-testid="demo-user-{username}"' in page.text
    assert "Do not deploy" in page.text
    assert "anyone can sign in as anyone" in page.text
    assert 'type="password"' not in page.text
    assert "<script" not in page.text
    assert "default-src 'none'" in page.headers["content-security-policy"]


async def test_token_endpoint_cors_allows_only_configured_origins(
    client: httpx.AsyncClient,
) -> None:
    allowed = await client.options(
        "/token",
        headers={"Origin": "http://localhost:8090", "Access-Control-Request-Method": "POST"},
    )
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:8090"
    denied = await client.options(
        "/token",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in denied.headers


@pytest.mark.parametrize(
    ("target", "status"),
    [
        ("http://localhost:8090/", 302),
        ("http://evil.example/", 400),
        ("http://user@localhost:8090/", 400),
    ],
)
async def test_logout_only_redirects_to_allowed_origins(
    client: httpx.AsyncClient, target: str, status: int
) -> None:
    response = await client.get(
        "/logout", params={"post_logout_redirect_uri": target, "state": "s1"}
    )
    assert response.status_code == status
    if status == 302:
        assert response.headers["location"] == "http://localhost:8090/?state=s1"


async def test_dev_token(client: httpx.AsyncClient) -> None:
    response = await client.post("/dev/token", json={"username": "orchard-admin"})
    assert response.status_code == 200
    claims = await verify(client, response.json()["access_token"], "insights-api")
    assert claims["tenant_id"] == ORCHARD_TENANT_ID
    assert claims["roles"] == ["admin"]
    assert (await client.post("/dev/token", json={"username": "nobody"})).status_code == 404


async def test_logs_never_contain_codes_or_tokens(
    client: httpx.AsyncClient, pkce: Pkce, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="dev_issuer")
    code = await get_code(client, pkce)
    body = (await exchange(client, code, pkce.verifier)).json()

    logged = " ".join(f"{r.getMessage()} {getattr(r, 'fields', {})}" for r in caplog.records)
    assert "token.issued" in logged
    for secret in (code, pkce.verifier, body["access_token"], body["id_token"]):
        assert secret not in logged
