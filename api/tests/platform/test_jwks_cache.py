"""The JWKS cache in isolation: TTL, unknown-kid re-fetch with cool-down, discovery."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from support import jwks_for

from insights_api.auth import JwksCache, JwksError, UnknownKeyError

ISSUER = "http://issuer.test"
DISCOVERY = f"{ISSUER}/.well-known/openid-configuration"
KEYS = "http://issuer.test/keys"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Issuer:
    def __init__(self, keys: dict[str, Any], *, discovery_issuer: str = ISSUER) -> None:
        self.keys = keys
        self.discovery_issuer = discovery_issuer
        self.hits: list[str] = []
        self.fail = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.hits.append(url)
        if self.fail:
            return httpx.Response(503)
        if url == DISCOVERY:
            return httpx.Response(200, json={"issuer": self.discovery_issuer, "jwks_uri": KEYS})
        if url == KEYS:
            return httpx.Response(200, json=self.keys)
        return httpx.Response(404)


@pytest.fixture(scope="module")
def key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def make_cache(issuer: Issuer, clock: Clock, *, jwks_url: str | None = KEYS) -> JwksCache:
    http = httpx.AsyncClient(transport=httpx.MockTransport(issuer.handler))
    return JwksCache(
        http,
        issuer=ISSUER,
        jwks_url=jwks_url,
        ttl_seconds=300,
        refresh_cooldown_seconds=30,
        clock=clock,
    )


async def test_keys_are_cached_until_the_ttl(key: rsa.RSAPrivateKey) -> None:
    issuer, clock = Issuer(jwks_for(key, "k1")), Clock()
    cache = make_cache(issuer, clock)
    assert (await cache.get_signing_key("k1")).key_id == "k1"
    await cache.get_signing_key("k1")
    assert len(issuer.hits) == 1
    clock.now += 301
    await cache.get_signing_key("k1")
    assert len(issuer.hits) == 2


async def test_unknown_kid_refetches_at_most_once_per_cooldown(key: rsa.RSAPrivateKey) -> None:
    issuer, clock = Issuer(jwks_for(key, "k1")), Clock()
    cache = make_cache(issuer, clock)
    await cache.get_signing_key("k1")
    with pytest.raises(UnknownKeyError):
        await cache.get_signing_key("nope")  # within the cool-down of the first fetch
    assert len(issuer.hits) == 1

    clock.now += 31
    for _ in range(5):
        with pytest.raises(UnknownKeyError):
            await cache.get_signing_key("nope")
    assert len(issuer.hits) == 2  # one re-fetch, then the cool-down holds


async def test_rotated_key_is_picked_up_after_cooldown(key: rsa.RSAPrivateKey) -> None:
    issuer, clock = Issuer(jwks_for(key, "old")), Clock()
    cache = make_cache(issuer, clock)
    await cache.get_signing_key("old")
    issuer.keys = jwks_for(key, "new")
    clock.now += 31
    assert (await cache.get_signing_key("new")).key_id == "new"


async def test_discovery_finds_jwks_uri(key: rsa.RSAPrivateKey) -> None:
    issuer, clock = Issuer(jwks_for(key, "k1")), Clock()
    cache = make_cache(issuer, clock, jwks_url=None)
    await cache.get_signing_key("k1")
    assert issuer.hits == [DISCOVERY, KEYS]


async def test_discovery_with_a_different_issuer_is_refused(key: rsa.RSAPrivateKey) -> None:
    issuer = Issuer(jwks_for(key, "k1"), discovery_issuer="http://evil.test")
    cache = make_cache(issuer, Clock(), jwks_url=None)
    with pytest.raises(JwksError):
        await cache.get_signing_key("k1")


async def test_failed_refresh_keeps_existing_keys(key: rsa.RSAPrivateKey) -> None:
    issuer, clock = Issuer(jwks_for(key, "k1")), Clock()
    cache = make_cache(issuer, clock)
    await cache.get_signing_key("k1")
    issuer.fail = True
    clock.now += 301
    assert (await cache.get_signing_key("k1")).key_id == "k1"


async def test_unreachable_issuer_without_keys_is_an_outage(key: rsa.RSAPrivateKey) -> None:
    issuer = Issuer(jwks_for(key, "k1"))
    issuer.fail = True
    cache = make_cache(issuer, Clock())
    with pytest.raises(JwksError) as raised:
        await cache.get_signing_key("k1")
    assert not isinstance(raised.value, UnknownKeyError)
