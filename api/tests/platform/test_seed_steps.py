"""The seed script's steps, without a database."""

from __future__ import annotations

import pytest

from insights_api import seed as seed_module
from insights_api.config import SeedSettings
from insights_api.seed import parse_step, seed, seed_data, seed_tenants


@pytest.fixture
def no_database_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("MIGRATION_DATABASE_URL", raising=False)
    return monkeypatch


def test_step_defaults_to_all() -> None:
    assert parse_step([]) == "all"


@pytest.mark.parametrize("step", ["all", "tenants", "data"])
def test_step_is_parsed(step: str) -> None:
    assert parse_step(["--step", step]) == step


def test_unknown_step_is_refused() -> None:
    with pytest.raises(SystemExit):
        parse_step(["--step", "everything"])


async def test_tenants_step_needs_the_owner_connection(
    no_database_env: pytest.MonkeyPatch,
) -> None:
    no_database_env.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@h/db")
    with pytest.raises(RuntimeError, match="MIGRATION_DATABASE_URL"):
        await seed_tenants(SeedSettings())


async def test_data_step_needs_the_runtime_connection(
    no_database_env: pytest.MonkeyPatch,
) -> None:
    no_database_env.setenv("MIGRATION_DATABASE_URL", "postgresql+asyncpg://o:p@h/db")
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        await seed_data(SeedSettings())


@pytest.mark.parametrize(
    ("step", "expected"),
    [("all", ["tenants", "data"]), ("tenants", ["tenants"]), ("data", ["data"])],
)
async def test_each_step_runs_only_its_half(
    no_database_env: pytest.MonkeyPatch, step: seed_module.Step, expected: list[str]
) -> None:
    calls: list[str] = []

    async def fake_tenants(settings: SeedSettings) -> None:
        calls.append("tenants")

    async def fake_data(settings: SeedSettings) -> None:
        calls.append("data")

    no_database_env.setattr(seed_module, "seed_tenants", fake_tenants)
    no_database_env.setattr(seed_module, "seed_data", fake_data)
    await seed(SeedSettings(), step)
    assert calls == expected
