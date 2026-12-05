"""Settings from the environment. An empty variable counts as unset."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from urllib.parse import urlsplit

from dev_issuer.passwords import parse_hash
from dev_issuer.users import DEMO_USERS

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


def parse_password_hashes(raw: str) -> dict[str, str]:
    """Parse ``username=scrypt:...,username=scrypt:...``; empty means open mode.

    Errors name the username at most, never the value after ``=``, in case a
    password was pasted where a hash belongs.
    """
    hashes: dict[str, str] = {}
    for item in raw.split(","):
        if not item.strip():
            continue
        username, sep, encoded = item.partition("=")
        username = username.strip()
        if not sep or not username:
            raise ValueError("DEMO_USER_PASSWORD_HASHES entries must be username=scrypt:...")
        if username in hashes:
            raise ValueError(f"DEMO_USER_PASSWORD_HASHES lists {username!r} twice")
        hashes[username] = encoded.strip()
    _validate_password_hashes(hashes)
    return hashes


def _validate_password_hashes(hashes: Mapping[str, str]) -> None:
    for username, encoded in hashes.items():
        if username not in DEMO_USERS:
            raise ValueError(f"DEMO_USER_PASSWORD_HASHES: {username!r} is not a demo user")
        try:
            parse_hash(encoded)
        except ValueError as exc:
            raise ValueError(
                f"DEMO_USER_PASSWORD_HASHES: hash for {username!r} is malformed ({exc})"
            ) from None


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
    # username -> scrypt hash (see passwords.py). Empty means open mode: the
    # picker where anyone can be anyone. Validated however Settings is built,
    # so a bad value fails at startup rather than at the first sign-in.
    password_hashes: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        _validate_password_hashes(self.password_hashes)
        object.__setattr__(self, "password_hashes", MappingProxyType(dict(self.password_hashes)))

    @property
    def password_mode(self) -> bool:
        return bool(self.password_hashes)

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
            password_hashes=parse_password_hashes(env.get("DEMO_USER_PASSWORD_HASHES", "")),
        )
