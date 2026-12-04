"""Alembic environment: async, asyncpg, run as the schema owner.

The URL comes from ``config.attributes["database_url"]`` (tests) or the
``MIGRATION_DATABASE_URL`` environment variable. ``DB_AUTH_MODE`` is honoured
so that migrations can also sign in with Microsoft Entra.
"""

from __future__ import annotations

import asyncio
import os
from logging.config import fileConfig
from typing import cast

from alembic import context
from sqlalchemy.engine import Connection

from insights_api.db import AuthMode, Database
from insights_api.models import Base

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _database_url() -> str:
    url = config.attributes.get("database_url") or os.environ.get("MIGRATION_DATABASE_URL")
    if not url:
        raise RuntimeError("Set MIGRATION_DATABASE_URL to the schema owner's connection URL.")
    return str(url)


def run_migrations_offline() -> None:
    context.configure(url=_database_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def _run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    auth_mode = cast(AuthMode, os.environ.get("DB_AUTH_MODE") or "password")
    database = Database.connect(_database_url(), auth_mode=auth_mode, pooled=False)
    try:
        async with database.engine.connect() as connection:
            await connection.run_sync(_run)
    finally:
        await database.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
