"""DB_AUTH_MODE=azure_identity, with a fake credential.

These tests prove the wiring (the token is fetched for the right scope, cached,
and handed to asyncpg as the password of a real connection). They do not and
cannot prove anything about Azure itself: this mode has never been run against
Azure Database for PostgreSQL.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest
from sqlalchemy import URL, make_url, text
from support import DatabaseUrls

from insights_api.db import Database, connect_args_for
from insights_api.db.azure import ENTRA_POSTGRES_SCOPE, EntraPasswordProvider


@dataclass(frozen=True)
class FakeToken:
    token: str
    expires_on: int


@dataclass
class FakeCredential:
    token: str
    expires_on: int = 10_000
    scopes: list[tuple[str, ...]] = field(default_factory=list)
    closed: bool = False

    async def get_token(self, *scopes: str, **_kwargs: Any) -> FakeToken:
        self.scopes.append(scopes)
        return FakeToken(self.token, self.expires_on)

    async def close(self) -> None:
        self.closed = True


async def test_token_is_requested_for_the_postgres_scope_and_cached() -> None:
    now = [1000.0]
    credential = FakeCredential("t1", expires_on=5000)
    provider = EntraPasswordProvider(credential, refresh_margin_seconds=300, clock=lambda: now[0])
    assert await provider() == "t1"
    assert await provider() == "t1"
    assert credential.scopes == [(ENTRA_POSTGRES_SCOPE,)]

    now[0] = 4800.0  # inside the refresh margin
    credential.token = "t2"
    assert await provider() == "t2"
    assert len(credential.scopes) == 2


def test_password_mode_adds_nothing() -> None:
    assert connect_args_for("postgresql+asyncpg://u:p@h/db", "password") == ({}, None)


def test_azure_mode_refuses_a_url_with_a_password() -> None:
    with pytest.raises(ValueError, match="must not contain a password"):
        connect_args_for("postgresql+asyncpg://u:p@h/db", "azure_identity", FakeCredential("t"))


async def test_azure_mode_passes_the_token_as_the_asyncpg_password(
    migrated: DatabaseUrls,
) -> None:
    url = make_url(migrated.runtime)
    assert url.password is not None
    # The fake "Entra token" is the test role's password, so a real connection
    # succeeds only if asyncpg really called the provider for its password.
    credential = FakeCredential(url.password)
    passwordless = URL.create(
        url.drivername, username=url.username, host=url.host, port=url.port, database=url.database
    ).render_as_string(hide_password=False)
    database = Database.connect(passwordless, auth_mode="azure_identity", credential=credential)
    try:
        async with database.engine.connect() as connection:
            user = await connection.scalar(text("SELECT current_user"))
        assert user == url.username
        assert credential.scopes == [(ENTRA_POSTGRES_SCOPE,)]
    finally:
        await database.dispose()
    assert credential.closed
