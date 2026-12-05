"""Application factory, and ``insights_api.main:app`` for uvicorn."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from functools import cache

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import SecretStr

from insights_api import __version__
from insights_api.auth import JwksCache, TokenValidator
from insights_api.config import Settings
from insights_api.contracts import DecisionModel, NarrativeProvider
from insights_api.db import Database
from insights_api.decisions import make_decision_model
from insights_api.errors import install_error_handlers
from insights_api.logging import configure_logging, get_logger
from insights_api.middleware import BodySizeLimitMiddleware, RequestContextMiddleware
from insights_api.narrative import make_provider
from insights_api.routers import (
    admin,
    builds,
    customers,
    datasets,
    health,
    me,
    profiles,
    samples,
    workspace,
)
from insights_api.state import AppState

API_PREFIX = "/api/v1"
# Room for multipart boundaries and the other form fields on top of the file itself.
_MULTIPART_OVERHEAD_BYTES = 64 * 1024
_JWKS_TIMEOUT = httpx.Timeout(5.0)

_log = get_logger(__name__)


def _secret(value: SecretStr | None) -> str | None:
    return value.get_secret_value() if value is not None else None


def create_app(
    settings: Settings | None = None,
    *,
    jwks_http_client: httpx.AsyncClient | None = None,
    narrative_provider: NarrativeProvider | None = None,
    decision_model: DecisionModel | None = None,
) -> FastAPI:
    """Build the app. Injected clients and providers are used as-is and not closed here."""
    settings = settings or Settings()
    configure_logging(settings.log_level, settings.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            database = Database.connect(
                settings.database_url,
                auth_mode=settings.db_auth_mode,
                pool_size=settings.db_pool_size,
            )
            stack.push_async_callback(database.dispose)

            jwks_http = jwks_http_client
            if jwks_http is None:
                jwks_http = await stack.enter_async_context(
                    httpx.AsyncClient(timeout=_JWKS_TIMEOUT)
                )
            validator = TokenValidator(
                JwksCache(
                    jwks_http,
                    issuer=settings.oidc_issuer,
                    jwks_url=settings.oidc_jwks_url,
                    ttl_seconds=settings.jwks_cache_ttl_seconds,
                    refresh_cooldown_seconds=settings.jwks_refresh_cooldown_seconds,
                ),
                issuer=settings.oidc_issuer,
                audience=settings.oidc_audience,
                algorithms=settings.oidc_algorithms,
                tenant_claim=settings.oidc_tenant_claim,
                roles_claim=settings.oidc_roles_claim,
                leeway_seconds=settings.oidc_leeway_seconds,
            )

            provider, decider = narrative_provider, decision_model
            if provider is None or decider is None:
                provider_http = await stack.enter_async_context(
                    httpx.AsyncClient(timeout=settings.provider_timeout_seconds)
                )
                provider = provider or make_provider(
                    settings.narrative_provider,
                    anthropic_api_key=_secret(settings.anthropic_api_key),
                    anthropic_model=settings.anthropic_model,
                    http_client=provider_http,
                )
                decider = decider or make_decision_model(
                    settings.decision_provider,
                    jev_api_key=_secret(settings.jev_api_key),
                    jev_base_url=settings.jev_base_url,
                    jev_model=settings.jev_model,
                    http_client=provider_http,
                )

            app.state.insights = AppState(
                settings=settings,
                database=database,
                token_validator=validator,
                narrative_provider=provider,
                decision_model=decider,
            )
            _log.info(
                "startup",
                narrative_provider=provider.name,
                decision_model=decider.name,
                db_auth_mode=settings.db_auth_mode,
            )
            yield
            _log.info("shutdown")

    app = FastAPI(
        title="Customer insights API (portfolio sample)",
        version=__version__,
        lifespan=lifespan,
    )
    install_error_handlers(app)

    # Starlette runs the last-added middleware outermost.
    app.add_middleware(
        BodySizeLimitMiddleware, max_bytes=settings.max_upload_bytes + _MULTIPART_OVERHEAD_BYTES
    )
    app.add_middleware(RequestContextMiddleware)
    if settings.cors_allow_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_allow_origins,
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
            expose_headers=["X-Request-ID"],
        )

    app.include_router(health.router)
    for router in (
        me.router,
        datasets.router,
        profiles.router,
        builds.router,
        customers.router,
        workspace.router,
        samples.router,
        admin.router,
    ):
        app.include_router(router, prefix=API_PREFIX)
    return app


@cache
def _default_app() -> FastAPI:
    return create_app()


def __getattr__(name: str) -> FastAPI:
    # ``app`` is built on first access (uvicorn's ``insights_api.main:app``) rather
    # than at import, so importing ``create_app`` does not require the environment.
    if name == "app":
        return _default_app()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
