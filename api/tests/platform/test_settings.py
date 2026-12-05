from __future__ import annotations

import pytest
from pydantic import ValidationError

from insights_api.config import SeedSettings, Settings

REQUIRED = {"DATABASE_URL": "postgresql+asyncpg://u:p@h/db", "OIDC_ISSUER": "http://issuer"}


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    return monkeypatch


def test_empty_string_counts_as_unset(env: pytest.MonkeyPatch) -> None:
    env.setenv("OIDC_AUDIENCE", "")
    env.setenv("OIDC_JWKS_URL", "")
    env.setenv("MAX_UPLOAD_BYTES", "")
    env.setenv("NARRATIVE_PROVIDER", "")
    settings = Settings()
    assert settings.oidc_audience == "insights-api"
    assert settings.oidc_jwks_url is None
    assert settings.max_upload_bytes == 20 * 1024 * 1024
    assert settings.narrative_provider == "stub"


def test_comma_separated_lists(env: pytest.MonkeyPatch) -> None:
    env.setenv("OIDC_ALGORITHMS", "RS256, ES256")
    env.setenv("CORS_ALLOW_ORIGINS", "http://a.test,http://b.test")
    settings = Settings()
    assert settings.oidc_algorithms == ["RS256", "ES256"]
    assert settings.cors_allow_origins == ["http://a.test", "http://b.test"]


@pytest.mark.parametrize("algorithms", ["none", "HS256", "RS256,HS512", "NONE"])
def test_symmetric_and_none_algorithms_are_refused(
    env: pytest.MonkeyPatch, algorithms: str
) -> None:
    env.setenv("OIDC_ALGORITHMS", algorithms)
    with pytest.raises(ValidationError):
        Settings()


def test_secrets_are_not_in_repr(env: pytest.MonkeyPatch) -> None:
    env.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-real-key")
    settings = Settings()
    assert "sk-test-not-a-real-key" not in repr(settings)


def test_seed_settings_do_not_need_oidc(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OIDC_ISSUER", raising=False)
    monkeypatch.setenv("DATABASE_URL", REQUIRED["DATABASE_URL"])
    assert SeedSettings().database_url == REQUIRED["DATABASE_URL"]


def test_seed_settings_accept_one_connection_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """A job that runs one seed step is given one database identity's URL."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("MIGRATION_DATABASE_URL", "postgresql+asyncpg://owner@h/db")
    settings = SeedSettings()
    assert settings.database_url is None
    assert settings.migration_database_url == "postgresql+asyncpg://owner@h/db"
