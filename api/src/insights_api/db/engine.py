"""The async engine and the only way the application opens a transaction."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from insights_api.db.azure import AsyncTokenCredential, EntraPasswordProvider, default_credential

AuthMode = Literal["password", "azure_identity"]

_SET_TENANT = text("SELECT set_config('app.tenant_id', :tid, true)")


def connect_args_for(
    url: str, auth_mode: AuthMode, credential: AsyncTokenCredential | None = None
) -> tuple[dict[str, Any], EntraPasswordProvider | None]:
    """asyncpg connect arguments for the chosen sign-in mode."""
    if auth_mode == "password":
        return {}, None
    if make_url(url).password is not None:
        raise ValueError("In azure_identity mode the database URL must not contain a password.")
    provider = EntraPasswordProvider(credential or default_credential())
    return {"password": provider}, provider


class Database:
    """Owns the engine. ``tenant_session`` is the one way to talk to tenant data."""

    def __init__(
        self, engine: AsyncEngine, *, password_provider: EntraPasswordProvider | None = None
    ) -> None:
        self.engine = engine
        self._password_provider = password_provider
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    @classmethod
    def connect(
        cls,
        url: str,
        *,
        auth_mode: AuthMode = "password",
        credential: AsyncTokenCredential | None = None,
        pool_size: int = 5,
        pooled: bool = True,
    ) -> Database:
        connect_args, provider = connect_args_for(url, auth_mode, credential)
        pool_args: dict[str, Any] = (
            {"pool_size": pool_size, "pool_pre_ping": True} if pooled else {"poolclass": NullPool}
        )
        engine = create_async_engine(url, connect_args=connect_args, **pool_args)
        return cls(engine, password_provider=provider)

    @asynccontextmanager
    async def tenant_session(self, tenant_id: UUID) -> AsyncIterator[AsyncSession]:
        """Open a transaction with ``app.tenant_id`` set for row-level security.

        The setting is transaction-local (``is_local = true``), so it is gone
        when the transaction ends and a pooled connection cannot carry one
        tenant's identity into the next request. Commits on success, rolls
        back on error.
        """
        async with self._sessions() as session, session.begin():
            await session.execute(_SET_TENANT, {"tid": str(tenant_id)})
            yield session

    async def ping(self) -> None:
        async with self.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    async def dispose(self) -> None:
        await self.engine.dispose()
        if self._password_provider is not None:
            await self._password_provider.close()
