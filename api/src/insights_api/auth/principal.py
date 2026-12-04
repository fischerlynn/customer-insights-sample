"""The authenticated caller, as the rest of the application sees it."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

ANALYST = "analyst"
ADMIN = "admin"

# A role grants itself plus everything listed here.
_IMPLIED_ROLES: dict[str, frozenset[str]] = {ADMIN: frozenset({ANALYST})}


@dataclass(frozen=True, slots=True)
class Principal:
    sub: str
    name: str | None
    email: str | None
    tenant_id: UUID
    roles: frozenset[str]

    def has_role(self, role: str) -> bool:
        return any(role == held or role in _IMPLIED_ROLES.get(held, ()) for held in self.roles)
