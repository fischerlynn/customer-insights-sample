"""Passwordless PostgreSQL sign-in with a Microsoft Entra access token.

In ``DB_AUTH_MODE=azure_identity`` the database password is a short-lived
Entra token for the Azure Database for PostgreSQL scope. asyncpg accepts a
coroutine function as ``password`` and calls it for every new connection, so
pooled connections opened after a token expires get a fresh one.

``azure-identity`` is an optional extra (``insights-api[azure]``) and is
imported only when this mode is used.

NOTE: this module has been exercised only with a fake credential in the test
suite (including a real asyncpg connection that receives the fake token as its
password). It has never been run against Azure.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, Protocol

ENTRA_POSTGRES_SCOPE = "https://ossrdbms-aad.database.windows.net/.default"


class AccessTokenLike(Protocol):
    @property
    def token(self) -> str: ...

    @property
    def expires_on(self) -> int: ...


class AsyncTokenCredential(Protocol):
    """The subset of ``azure.core.credentials_async.AsyncTokenCredential`` used here."""

    async def get_token(self, *scopes: str, **kwargs: Any) -> AccessTokenLike: ...

    async def close(self) -> None: ...


def default_credential() -> AsyncTokenCredential:
    """``DefaultAzureCredential``: managed identity in Azure, developer sign-in locally."""
    try:
        from azure.identity.aio import DefaultAzureCredential
    except ImportError as exc:  # pragma: no cover - depends on the installed extras
        raise RuntimeError(
            "DB_AUTH_MODE=azure_identity needs the 'azure' extra: pip install 'insights-api[azure]'"
        ) from exc
    credential: AsyncTokenCredential = DefaultAzureCredential()
    return credential


class EntraPasswordProvider:
    """Async callable returning a valid token, reusing it until shortly before expiry."""

    def __init__(
        self,
        credential: AsyncTokenCredential,
        *,
        refresh_margin_seconds: float = 300.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._credential = credential
        self._margin = refresh_margin_seconds
        self._clock = clock
        self._token: str | None = None
        self._expires_on = 0.0

    async def __call__(self) -> str:
        if self._token is None or self._clock() >= self._expires_on - self._margin:
            access = await self._credential.get_token(ENTRA_POSTGRES_SCOPE)
            self._token = access.token
            self._expires_on = float(access.expires_on)
        return self._token

    async def close(self) -> None:
        await self._credential.close()
