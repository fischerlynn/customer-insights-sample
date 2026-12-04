"""An async cache of the issuer's signing keys (JWKS).

Keys are cached for ``ttl_seconds``. A token whose ``kid`` is not in the cache
triggers one re-fetch (the issuer may have rotated keys), but at most once per
``refresh_cooldown_seconds``: otherwise anyone could make the API hammer the
issuer by sending tokens with random key ids. If a refresh fails, the keys we
already have keep working.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Any

import httpx
import jwt

from insights_api.logging import get_logger

_log = get_logger(__name__)


class JwksError(Exception):
    """The signing keys could not be obtained."""


class UnknownKeyError(JwksError):
    """The token names a key id the issuer does not publish."""


class JwksCache:
    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        issuer: str,
        jwks_url: str | None = None,
        ttl_seconds: float = 300.0,
        refresh_cooldown_seconds: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = http
        self._issuer = issuer
        self._jwks_url = jwks_url
        self._ttl = ttl_seconds
        self._cooldown = refresh_cooldown_seconds
        self._clock = clock
        self._lock = asyncio.Lock()
        self._keys: dict[str, jwt.PyJWK] = {}
        self._expires_at = float("-inf")
        self._last_attempt = float("-inf")

    async def get_signing_key(self, kid: str) -> jwt.PyJWK:
        key = self._keys.get(kid)
        if key is not None and self._clock() < self._expires_at:
            return key

        async with self._lock:
            now = self._clock()
            stale = now >= self._expires_at
            unknown = kid not in self._keys
            if (stale or unknown) and now - self._last_attempt >= self._cooldown:
                await self._refresh()
            key = self._keys.get(kid)

        if key is None:
            raise UnknownKeyError("The token was signed with an unknown key.")
        return key

    async def _refresh(self) -> None:
        self._last_attempt = self._clock()
        try:
            url = self._jwks_url or await self._discover_jwks_url()
            document = await self._get_json(url)
            key_set = jwt.PyJWKSet.from_dict(document)
        except (httpx.HTTPError, ValueError, jwt.PyJWKSetError, JwksError) as exc:
            _log.warning(
                "jwks_refresh_failed", error=type(exc).__name__, have_keys=bool(self._keys)
            )
            if not self._keys:
                raise JwksError("Signing keys are unavailable.") from exc
            return

        self._keys = {
            key.key_id: key
            for key in key_set.keys
            if key.key_id and key.public_key_use in (None, "sig")
        }
        self._expires_at = self._clock() + self._ttl
        _log.info("jwks_refreshed", keys=len(self._keys))

    async def _discover_jwks_url(self) -> str:
        """Find ``jwks_uri`` in the issuer's OpenID configuration and cache it."""
        url = f"{self._issuer.rstrip('/')}/.well-known/openid-configuration"
        document = await self._get_json(url)
        if document.get("issuer") != self._issuer:
            raise JwksError("The discovery document names a different issuer.")
        jwks_uri = document.get("jwks_uri")
        if not isinstance(jwks_uri, str) or not jwks_uri:
            raise JwksError("The discovery document has no jwks_uri.")
        self._jwks_url = jwks_uri
        return jwks_uri

    async def _get_json(self, url: str) -> dict[str, Any]:
        response = await self._http.get(url, headers={"Accept": "application/json"})
        response.raise_for_status()
        document = response.json()
        if not isinstance(document, dict):
            raise JwksError("Expected a JSON object.")
        return document
