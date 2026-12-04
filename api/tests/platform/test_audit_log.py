"""The hash-chained audit log: it verifies, tampering is detected, and it is append-only."""

from __future__ import annotations

import asyncpg
import httpx
import pytest
from support import LEDGER_TENANT, ORCHARD_ID, TokenFactory, World, upload

from insights_api.synth import csv_with_identifiers

SET_TENANT = "SELECT set_config('app.tenant_id', $1, true)"


async def test_chain_verifies_and_lists_newest_first(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World
) -> None:
    headers = tokens.headers("orchard-admin")
    verify = (await api.get("/api/v1/admin/audit/verify", headers=headers)).json()
    assert verify["valid"] is True
    assert verify["first_invalid_seq"] is None
    assert verify["entries"] >= 2

    listing = (await api.get("/api/v1/admin/audit", headers=headers)).json()
    seqs = [entry["seq"] for entry in listing["items"]]
    assert seqs == sorted(seqs, reverse=True)
    assert listing["total"] == verify["entries"]
    newest, older = listing["items"][0], listing["items"][1]
    assert newest["prev_hash"] == older["hash"]
    actions = {entry["action"] for entry in listing["items"]}
    assert {"dataset.accepted", "profile.built"} <= actions


async def test_tampering_is_detected_at_the_first_bad_entry(
    api: httpx.AsyncClient, tokens: TokenFactory, owner_conn: asyncpg.Connection
) -> None:
    headers = tokens.headers("ledger-admin")
    for i in range(3):
        response = await upload(api, tokens, "ledger-admin", f"probe {i}", csv_with_identifiers())
        assert response.status_code == 201
    before = (await api.get("/api/v1/admin/audit/verify", headers=headers)).json()
    assert before == {"valid": True, "entries": 3, "first_invalid_seq": None}

    # The owner is also subject to FORCE RLS, so it sets the tenant to tamper.
    async with owner_conn.transaction():
        await owner_conn.execute(SET_TENANT, str(LEDGER_TENANT.id))
        await owner_conn.execute(
            "UPDATE audit_log SET actor = 'someone-else' WHERE tenant_id = $1 AND seq = 2",
            LEDGER_TENANT.id,
        )

    after = (await api.get("/api/v1/admin/audit/verify", headers=headers)).json()
    assert after == {"valid": False, "entries": 3, "first_invalid_seq": 2}


@pytest.mark.parametrize("statement", ["UPDATE audit_log SET actor = 'x'", "DELETE FROM audit_log"])
async def test_runtime_role_cannot_change_the_log(
    runtime_conn: asyncpg.Connection, statement: str
) -> None:
    with pytest.raises(asyncpg.InsufficientPrivilegeError, match="permission denied"):
        async with runtime_conn.transaction():
            await runtime_conn.execute(SET_TENANT, str(ORCHARD_ID))
            await runtime_conn.execute(statement)
