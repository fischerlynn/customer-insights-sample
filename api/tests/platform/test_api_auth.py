"""Token validation through the real app, against a JWKS served by a mock transport."""

from __future__ import annotations

import base64
import json
import time

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from support import KID, ORCHARD_ID, TokenFactory, assert_problem

from insights_api.config import BuildSettings


def _b64(data: dict[str, object]) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


async def me(api: httpx.AsyncClient, token: str) -> httpx.Response:
    return await api.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})


async def test_valid_token(api: httpx.AsyncClient, tokens: TokenFactory) -> None:
    response = await me(api, tokens("orchard-analyst"))
    assert response.status_code == 200, response.text
    assert response.json() == {
        "sub": "orchard-analyst",
        "name": "Orchard Analyst",
        "email": "orchard-analyst@demo.example",
        "roles": ["analyst"],
        "tenant": {"id": str(ORCHARD_ID), "name": "Orchard Demo Retail", "slug": "orchard"},
        "build": BuildSettings().build_commit,
    }


async def test_missing_token(api: httpx.AsyncClient) -> None:
    response = await api.get("/api/v1/me")
    assert_problem(response, 401)
    assert response.headers["www-authenticate"].startswith("Bearer")


@pytest.mark.parametrize(
    ("label", "overrides", "remove"),
    [
        ("expired", {"exp": int(time.time()) - 3600, "iat": int(time.time()) - 7200}, ()),
        ("wrong audience", {"aud": "someone-else"}, ()),
        ("wrong issuer", {"iss": "http://evil.test"}, ()),
        ("missing tenant claim", {}, ("tenant_id",)),
        ("malformed tenant id", {"tenant_id": "not-a-uuid"}, ()),
        ("tenant id not a string", {"tenant_id": 42}, ()),
        ("missing exp", {}, ("exp",)),
        ("roles not a list", {"roles": {"admin": True}}, ()),
    ],
)
async def test_invalid_claims_are_rejected(
    api: httpx.AsyncClient,
    tokens: TokenFactory,
    label: str,
    overrides: dict[str, object],
    remove: tuple[str, ...],
) -> None:
    response = await me(api, tokens("orchard-admin", overrides=overrides, remove=remove))
    assert_problem(response, 401)


async def test_bad_signature(api: httpx.AsyncClient, tokens: TokenFactory) -> None:
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert_problem(await me(api, tokens(key=other_key)), 401)


async def test_unknown_kid(api: httpx.AsyncClient, tokens: TokenFactory) -> None:
    body = assert_problem(await me(api, tokens(kid="rotated-away")), 401)
    assert "unknown key" in body["detail"]


async def test_alg_none(api: httpx.AsyncClient, tokens: TokenFactory) -> None:
    header = {"alg": "none", "typ": "JWT", "kid": KID}
    token = f"{_b64(header)}.{_b64(tokens.claims('orchard-admin'))}."
    body = assert_problem(await me(api, token), 401)
    assert "algorithm" in body["detail"]


async def test_hs256_signed_with_any_secret(api: httpx.AsyncClient, tokens: TokenFactory) -> None:
    token = jwt.encode(
        tokens.claims("orchard-admin"),
        "a-shared-secret-" * 4,
        algorithm="HS256",
        headers={"kid": KID},
    )
    assert_problem(await me(api, token), 401)


@pytest.mark.parametrize("header", ["Bearer", "Basic abc", "Bearer not.a.jwt", "Token x"])
async def test_malformed_authorization_header(api: httpx.AsyncClient, header: str) -> None:
    assert_problem(await api.get("/api/v1/me", headers={"Authorization": header}), 401)
