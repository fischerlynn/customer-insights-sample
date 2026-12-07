from __future__ import annotations

import re

import httpx

from .conftest import Pkce
from .test_flow import authorize_params


async def test_pages_link_an_icon_their_policy_allows(
    client: httpx.AsyncClient, pkce: Pkce
) -> None:
    page = await client.get("/authorize", params=authorize_params(pkce))
    match = re.search(r'<link rel="icon" type="image/svg\+xml" href="(/[^"]+)">', page.text)
    assert match is not None

    directives = {
        name: value.strip()
        for name, _, value in (
            part.strip().partition(" ")
            for part in page.headers["content-security-policy"].split(";")
        )
    }
    assert directives["default-src"] == "'none'"
    assert directives["img-src"] == "'self'"

    icon = await client.get(match.group(1))
    assert icon.status_code == 200
    assert icon.headers["content-type"].startswith("image/svg+xml")
    assert icon.headers["x-content-type-options"] == "nosniff"
    assert icon.text.startswith("<svg")
