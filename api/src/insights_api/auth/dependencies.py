"""FastAPI dependencies: who is calling, and may they do this?"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Request

from insights_api.auth.jwks import JwksError
from insights_api.auth.principal import ADMIN, Principal
from insights_api.auth.tokens import InvalidTokenError
from insights_api.errors import ForbiddenError, ServiceUnavailableError, UnauthorizedError
from insights_api.logging import get_logger
from insights_api.state import AppState, get_app_state

_log = get_logger(__name__)


def _bearer_token(request: Request) -> str:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise UnauthorizedError()
    return token


async def get_principal(
    request: Request, state: Annotated[AppState, Depends(get_app_state)]
) -> Principal:
    token = _bearer_token(request)
    try:
        principal = await state.token_validator.validate(token)
    except InvalidTokenError as exc:
        raise UnauthorizedError(str(exc)) from exc
    except JwksError as exc:
        _log.error("token_verification_unavailable")
        raise ServiceUnavailableError("Tokens cannot be verified right now.") from exc

    # Read by the access-log middleware; ids only, never the token.
    request.state.tenant_id = str(principal.tenant_id)
    request.state.subject = principal.sub
    return principal


def require_role(role: str) -> Callable[[Principal], Awaitable[Principal]]:
    async def dependency(principal: Annotated[Principal, Depends(get_principal)]) -> Principal:
        if not principal.has_role(role):
            raise ForbiddenError(f"This action requires the {role!r} role.")
        return principal

    return dependency


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]
AdminPrincipal = Annotated[Principal, Depends(require_role(ADMIN))]
