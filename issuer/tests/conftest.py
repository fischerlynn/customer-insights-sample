from __future__ import annotations

import base64
import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
import pytest
from fastapi import FastAPI

from dev_issuer.app import create_app, pkce_challenge
from dev_issuer.config import Settings

ISSUER = "http://localhost:9000"
WEB_ORIGIN = "http://localhost:8090"
REDIRECT_URI = f"{WEB_ORIGIN}/auth/callback"


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@dataclass(frozen=True)
class Pkce:
    verifier: str
    challenge: str


@pytest.fixture
def settings() -> Settings:
    return Settings(issuer_url=ISSUER, allowed_origins=(WEB_ORIGIN, "http://localhost:5173"))


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def app(settings: Settings, clock: FakeClock) -> FastAPI:
    return create_app(settings, clock=clock)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url=ISSUER) as c:
        yield c


@pytest.fixture
def pkce() -> Pkce:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    return Pkce(verifier, pkce_challenge(verifier))
