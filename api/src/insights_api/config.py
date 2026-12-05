"""Runtime settings, read from environment variables (no prefix).

An empty-string variable counts as unset, so ``FOO=`` in a compose file falls
back to the default instead of failing validation or becoming ``""``.

The settings are split so the seed script, which never validates a token,
does not require the OIDC variables.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

CommaList = Annotated[list[str], NoDecode]


def _split_commas(value: object) -> object:
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


class _Base(BaseSettings):
    model_config = SettingsConfigDict(env_ignore_empty=True, extra="ignore", frozen=True)


class _DatabaseAuth(_Base):
    migration_database_url: str | None = None
    db_auth_mode: Literal["password", "azure_identity"] = "password"
    db_pool_size: int = Field(default=5, ge=1)


class DatabaseSettings(_DatabaseAuth):
    database_url: str


class ProviderSettings(_Base):
    narrative_provider: str = "stub"
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str | None = None
    decision_provider: str = "deterministic"
    jev_api_key: SecretStr | None = None
    jev_base_url: str = "https://api.typesafe.ai"
    jev_model: str = "jev-latest"
    provider_timeout_seconds: float = Field(default=30.0, gt=0)


class BuildSettings(_Base):
    """What this deployment is, and how much of the paid decision model a tenant may use."""

    build_commit: str = "local"
    # Calls to the decision model per tenant per UTC day; 0 means unlimited.
    decision_daily_call_limit: int = Field(default=200, ge=0)


class LoggingSettings(_Base):
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "console"] = "json"

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_level(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value


class SeedSettings(_DatabaseAuth, ProviderSettings, BuildSettings, LoggingSettings):
    """What ``python -m insights_api.seed`` needs.

    Each step needs only its own connection (the seed script checks), so a job
    that runs one step as one database identity does not have to be given the
    other identity's URL.
    """

    database_url: str | None = None


class Settings(DatabaseSettings, ProviderSettings, BuildSettings, LoggingSettings):
    """Everything the API needs."""

    # Token validation (issuer-agnostic)
    oidc_issuer: str
    oidc_audience: str = "insights-api"
    oidc_jwks_url: str | None = None
    oidc_tenant_claim: str = "tenant_id"
    oidc_roles_claim: str = "roles"
    oidc_algorithms: CommaList = ["RS256"]
    oidc_leeway_seconds: int = Field(default=30, ge=0)
    jwks_cache_ttl_seconds: float = Field(default=300.0, gt=0)
    jwks_refresh_cooldown_seconds: float = Field(default=30.0, ge=0)

    # HTTP
    max_upload_bytes: int = Field(default=20 * 1024 * 1024, gt=0)
    cors_allow_origins: CommaList = []

    @field_validator("oidc_algorithms", "cors_allow_origins", mode="before")
    @classmethod
    def _comma_separated(cls, value: object) -> object:
        return _split_commas(value)

    @field_validator("oidc_algorithms")
    @classmethod
    def _asymmetric_only(cls, value: list[str]) -> list[str]:
        # A shared-secret (HS*) algorithm would let anyone holding the JWKS "key"
        # mint tokens, and "none" disables signatures entirely.
        if not value:
            raise ValueError("at least one algorithm is required")
        for alg in value:
            if alg.lower() == "none" or alg.upper().startswith("HS"):
                raise ValueError(f"algorithm {alg!r} is not allowed")
        return value
