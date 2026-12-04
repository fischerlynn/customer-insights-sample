"""Settings from the environment. An empty variable counts as unset."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

DEFAULT_ORIGINS = "http://localhost:8090,http://localhost:5173"


def _env(environ: Mapping[str, str], name: str, default: str) -> str:
    value = environ.get(name, "").strip()
    return value or default


def _parse_origin(raw: str) -> str:
    """Accept exactly scheme://host[:port]; anything else is a configuration mistake."""
    origin = raw.strip().rstrip("/")
    parts = urlsplit(origin)
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username is not None
        or parts.path
        or parts.query
        or parts.fragment
    ):
        raise ValueError(f"ALLOWED_WEB_ORIGINS entry is not a bare origin: {raw!r}")
    return origin


@dataclass(frozen=True)
class Settings:
    issuer_url: str = "http://localhost:9000"
    allowed_origins: tuple[str, ...] = ("http://localhost:8090", "http://localhost:5173")
    token_audience: str = "insights-api"  # noqa: S105 - an audience name, not a secret
    client_id: str = "insights-web"
    access_token_ttl_seconds: int = 3600
    # Long enough for a person to click through, short enough that a leaked
    # code is useless by the time anyone could replay it.
    code_ttl_seconds: int = 60

    @property
    def redirect_uris(self) -> frozenset[str]:
        return frozenset(f"{origin}/auth/callback" for origin in self.allowed_origins)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if environ is None else environ
        origins = tuple(
            _parse_origin(item)
            for item in _env(env, "ALLOWED_WEB_ORIGINS", DEFAULT_ORIGINS).split(",")
            if item.strip()
        )
        if not origins:
            raise ValueError("ALLOWED_WEB_ORIGINS must list at least one origin")
        return cls(
            issuer_url=_env(env, "ISSUER_URL", cls.issuer_url).rstrip("/"),
            allowed_origins=origins,
            token_audience=_env(env, "TOKEN_AUDIENCE", cls.token_audience),
            client_id=_env(env, "CLIENT_ID", cls.client_id),
        )
