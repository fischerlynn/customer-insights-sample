"""The fixed demo users. Synthetic: the tenants and people do not exist."""

from __future__ import annotations

from dataclasses import dataclass

ORCHARD_TENANT_ID = "11111111-1111-4111-8111-111111111111"
HARBOR_TENANT_ID = "22222222-2222-4222-8222-222222222222"


@dataclass(frozen=True)
class DemoUser:
    username: str
    name: str
    tenant_id: str
    tenant_name: str
    roles: tuple[str, ...]

    @property
    def email(self) -> str:
        return f"{self.username}@demo.example"


DEMO_USERS: dict[str, DemoUser] = {
    user.username: user
    for user in (
        DemoUser(
            "orchard-analyst",
            "Orchard Analyst",
            ORCHARD_TENANT_ID,
            "Orchard Demo Retail",
            ("analyst",),
        ),
        DemoUser(
            "orchard-admin", "Orchard Admin", ORCHARD_TENANT_ID, "Orchard Demo Retail", ("admin",)
        ),
        DemoUser(
            "harbor-analyst", "Harbor Analyst", HARBOR_TENANT_ID, "Harbor Demo Travel", ("analyst",)
        ),
        DemoUser(
            "harbor-admin", "Harbor Admin", HARBOR_TENANT_ID, "Harbor Demo Travel", ("admin",)
        ),
    )
}
