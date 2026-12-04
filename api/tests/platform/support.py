"""Helpers shared by the platform tests (fixtures live in conftest.py)."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI

from insights_api.config import Settings
from insights_api.contracts import Claim, NarrativeContext, NarrativeDraft, NarrativeProvider
from insights_api.decisions import make_decision_model
from insights_api.main import create_app
from insights_api.narrative import make_provider
from insights_api.seed import DemoTenant

ISSUER = "http://issuer.test"
AUDIENCE = "insights-api"
JWKS_URL = f"{ISSUER}/.well-known/jwks.json"
KID = "test-key-1"

ORCHARD_ID = UUID("11111111-1111-4111-8111-111111111111")
HARBOR_ID = UUID("22222222-2222-4222-8222-222222222222")
# A third tenant whose audit chain the tamper test may break without affecting others.
LEDGER_TENANT = DemoTenant(
    id=UUID("33333333-3333-4333-8333-333333333333"),
    slug="ledger",
    name="Ledger Demo Test",
    dataset_name="unused",
    publish=False,
)

USERS: dict[str, tuple[UUID, list[str]]] = {
    "orchard-analyst": (ORCHARD_ID, ["analyst"]),
    "orchard-admin": (ORCHARD_ID, ["admin"]),
    "harbor-analyst": (HARBOR_ID, ["analyst"]),
    "harbor-admin": (HARBOR_ID, ["admin"]),
    "ledger-admin": (LEDGER_TENANT.id, ["admin"]),
}


def asyncpg_dsn(url: str) -> str:
    """SQLAlchemy URL -> plain asyncpg DSN."""
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


@dataclass(frozen=True)
class DatabaseUrls:
    runtime: str
    owner: str


# --- tokens -----------------------------------------------------------------


def jwks_for(key: rsa.RSAPrivateKey, kid: str = KID) -> dict[str, Any]:
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update(kid=kid, use="sig", alg="RS256")
    return {"keys": [jwk]}


@dataclass
class TokenFactory:
    key: rsa.RSAPrivateKey

    def claims(self, user: str) -> dict[str, Any]:
        tenant_id, roles = USERS[user]
        now = int(time.time())
        return {
            "iss": ISSUER,
            "sub": user,
            "aud": AUDIENCE,
            "iat": now,
            "exp": now + 3600,
            "tenant_id": str(tenant_id),
            "roles": roles,
            "name": user.replace("-", " ").title(),
            "email": f"{user}@demo.example",
        }

    def __call__(
        self,
        user: str = "orchard-analyst",
        *,
        overrides: Mapping[str, Any] | None = None,
        remove: Sequence[str] = (),
        key: rsa.RSAPrivateKey | None = None,
        kid: str = KID,
    ) -> str:
        claims = {**self.claims(user), **(overrides or {})}
        for name in remove:
            claims.pop(name, None)
        return jwt.encode(claims, key or self.key, algorithm="RS256", headers={"kid": kid})

    def headers(self, user: str = "orchard-analyst") -> dict[str, str]:
        return {"Authorization": f"Bearer {self(user)}"}


@dataclass
class JwksServer:
    """The issuer's endpoints, served in-process, counting requests."""

    document: dict[str, Any]
    requests: int = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        if str(request.url) == JWKS_URL:
            return httpx.Response(200, json=self.document)
        return httpx.Response(404)


# --- providers --------------------------------------------------------------


@dataclass
class ScriptedProvider:
    """A narrative provider whose output each test chooses; defaults to the offline stub."""

    name: str = "scripted"
    script: Callable[[NarrativeContext], NarrativeDraft] | None = None
    fallback: NarrativeProvider = field(default_factory=lambda: make_provider("stub"))

    async def generate(self, context: NarrativeContext) -> NarrativeDraft:
        if self.script is None:
            return await self.fallback.generate(context)
        return self.script(context)


def citing(
    *evidence_ids: str, text: str = "The profile rests on its cohort."
) -> Callable[[NarrativeContext], NarrativeDraft]:
    def script(_context: NarrativeContext) -> NarrativeDraft:
        return NarrativeDraft(claims=(Claim(text=text, evidence_ids=tuple(evidence_ids)),))

    return script


# --- the application --------------------------------------------------------


def make_settings(urls: DatabaseUrls, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": urls.runtime,
        "migration_database_url": urls.owner,
        "oidc_issuer": ISSUER,
        "oidc_audience": AUDIENCE,
        "oidc_jwks_url": JWKS_URL,
        "log_level": "WARNING",
        **overrides,
    }
    return Settings(**values)


@asynccontextmanager
async def running_app(
    urls: DatabaseUrls,
    jwks: JwksServer,
    provider: NarrativeProvider,
    **settings_overrides: Any,
) -> AsyncIterator[tuple[FastAPI, httpx.AsyncClient]]:
    """Start an app (lifespan included) and yield it with an in-process HTTP client."""
    async with httpx.AsyncClient(transport=httpx.MockTransport(jwks.handler)) as jwks_http:
        app = create_app(
            make_settings(urls, **settings_overrides),
            jwks_http_client=jwks_http,
            narrative_provider=provider,
            decision_model=make_decision_model("deterministic"),
        )
        transport = httpx.ASGITransport(app=app)
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=transport, base_url="http://api.test") as client,
        ):
            yield app, client


async def upload(
    client: httpx.AsyncClient, tokens: TokenFactory, user: str, name: str, data: bytes
) -> httpx.Response:
    return await client.post(
        "/api/v1/datasets",
        headers=tokens.headers(user),
        data={"name": name},
        files={"file": ("data.csv", data, "text/csv")},
    )


async def build(
    client: httpx.AsyncClient, tokens: TokenFactory, user: str, dataset_id: str
) -> httpx.Response:
    return await client.post(
        "/api/v1/profiles", headers=tokens.headers(user), json={"dataset_id": dataset_id}
    )


@dataclass(frozen=True)
class World:
    """One accepted dataset and one built profile per demo tenant, shared by read-only tests."""

    orchard_dataset: dict[str, Any]
    orchard_profile: dict[str, Any]
    orchard_customer: str
    harbor_dataset: dict[str, Any]
    harbor_profile: dict[str, Any]
    harbor_customer: str


def assert_problem(response: httpx.Response, status: int) -> dict[str, Any]:
    """The response is a problem+json document with the given status and a request id."""
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    body: dict[str, Any] = response.json()
    assert body["status"] == status
    assert body["type"] == "about:blank"
    assert {"title", "detail", "instance", "request_id"} <= body.keys()
    assert body["request_id"] == response.headers["x-request-id"]
    return body
