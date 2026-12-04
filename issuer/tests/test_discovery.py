from __future__ import annotations

import httpx
import pytest

from dev_issuer.config import Settings

from .conftest import ISSUER


async def test_discovery_document(client: httpx.AsyncClient) -> None:
    response = await client.get("/.well-known/openid-configuration")
    assert response.status_code == 200
    doc = response.json()
    assert doc["issuer"] == ISSUER
    assert doc["authorization_endpoint"] == f"{ISSUER}/authorize"
    assert doc["token_endpoint"] == f"{ISSUER}/token"
    assert doc["jwks_uri"] == f"{ISSUER}/.well-known/jwks.json"
    assert doc["end_session_endpoint"] == f"{ISSUER}/logout"
    assert doc["response_types_supported"] == ["code"]
    assert doc["grant_types_supported"] == ["authorization_code"]
    assert doc["code_challenge_methods_supported"] == ["S256"]
    assert doc["id_token_signing_alg_values_supported"] == ["RS256"]
    assert doc["token_endpoint_auth_methods_supported"] == ["none"]
    assert "openid" in doc["scopes_supported"]


async def test_jwks_publishes_only_public_rsa_material(client: httpx.AsyncClient) -> None:
    (key,) = (await client.get("/.well-known/jwks.json")).json()["keys"]
    assert key["kty"] == "RSA"
    assert key["alg"] == "RS256"
    assert key["use"] == "sig"
    assert key["kid"]
    assert {"d", "p", "q", "dp", "dq", "qi"}.isdisjoint(key)


async def test_healthz(client: httpx.AsyncClient) -> None:
    assert (await client.get("/healthz")).json() == {"status": "ok"}


def test_settings_from_env_treats_empty_as_unset() -> None:
    settings = Settings.from_env({"ISSUER_URL": "", "ALLOWED_WEB_ORIGINS": ""})
    assert settings.issuer_url == "http://localhost:9000"
    assert settings.redirect_uris == {
        "http://localhost:8090/auth/callback",
        "http://localhost:5173/auth/callback",
    }


def test_settings_reject_origins_with_paths() -> None:
    with pytest.raises(ValueError, match="bare origin"):
        Settings.from_env({"ALLOWED_WEB_ORIGINS": "http://localhost:8090/app"})
