"""Bearer token validation: signature, issuer, audience, expiry and required claims."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import jwt

from insights_api.auth.jwks import JwksCache, UnknownKeyError
from insights_api.auth.principal import Principal

_REQUIRED_REGISTERED_CLAIMS = ["exp", "iat", "iss", "aud", "sub"]


class InvalidTokenError(Exception):
    """The token must not be accepted. The message is safe to show the caller."""


class TokenValidator:
    def __init__(
        self,
        jwks: JwksCache,
        *,
        issuer: str,
        audience: str,
        algorithms: Sequence[str],
        tenant_claim: str = "tenant_id",
        roles_claim: str = "roles",
        leeway_seconds: int = 30,
    ) -> None:
        self._jwks = jwks
        self._issuer = issuer
        self._audience = audience
        self._algorithms = list(algorithms)
        self._tenant_claim = tenant_claim
        self._roles_claim = roles_claim
        self._leeway = leeway_seconds

    async def validate(self, token: str) -> Principal:
        claims = await self._verified_claims(token)
        return Principal(
            sub=str(claims["sub"]),
            name=_optional_str(claims.get("name")),
            email=_optional_str(claims.get("email")),
            tenant_id=self._tenant_id(claims),
            roles=self._roles(claims),
        )

    async def _verified_claims(self, token: str) -> dict[str, Any]:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.DecodeError as exc:
            raise InvalidTokenError("The token is malformed.") from exc

        # Checked before any key lookup so "none"/HS* tokens never reach the
        # cache and an attacker cannot choose the verification algorithm.
        if header.get("alg") not in self._algorithms:
            raise InvalidTokenError("The token algorithm is not allowed.")
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            raise InvalidTokenError("The token has no key id.")

        # JwksError other than an unknown key (issuer unreachable) propagates:
        # that is an outage on our side, not a bad token.
        try:
            signing_key = await self._jwks.get_signing_key(kid)
        except UnknownKeyError as exc:
            raise InvalidTokenError(str(exc)) from exc

        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                key=signing_key.key,
                algorithms=self._algorithms,
                audience=self._audience,
                issuer=self._issuer,
                leeway=self._leeway,
                options={"require": _REQUIRED_REGISTERED_CLAIMS},
            )
        except jwt.ExpiredSignatureError as exc:
            raise InvalidTokenError("The token has expired.") from exc
        except jwt.InvalidAudienceError as exc:
            raise InvalidTokenError("The token audience is not accepted.") from exc
        except jwt.InvalidIssuerError as exc:
            raise InvalidTokenError("The token issuer is not accepted.") from exc
        except jwt.MissingRequiredClaimError as exc:
            raise InvalidTokenError(f"The token is missing the {exc.claim!r} claim.") from exc
        except jwt.InvalidTokenError as exc:
            raise InvalidTokenError("The token signature or claims are invalid.") from exc
        return claims

    def _tenant_id(self, claims: dict[str, Any]) -> UUID:
        raw = claims.get(self._tenant_claim)
        if raw is None:
            raise InvalidTokenError(f"The token is missing the {self._tenant_claim!r} claim.")
        if not isinstance(raw, str):
            raise InvalidTokenError(f"The {self._tenant_claim!r} claim must be a UUID string.")
        try:
            return UUID(raw)
        except ValueError as exc:
            raise InvalidTokenError(f"The {self._tenant_claim!r} claim must be a UUID.") from exc

    def _roles(self, claims: dict[str, Any]) -> frozenset[str]:
        raw = claims.get(self._roles_claim, [])
        if isinstance(raw, str):  # some issuers send a space-separated string
            return frozenset(raw.split())
        if isinstance(raw, list) and all(isinstance(r, str) for r in raw):
            return frozenset(raw)
        raise InvalidTokenError(f"The {self._roles_claim!r} claim must be a list of strings.")


def _optional_str(value: object) -> str | None:
    return value if isinstance(value, str) else None
