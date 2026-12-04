"""The narrative may only cite evidence of the profile being built, for this tenant.

Each case builds a real profile through the API with a scripted provider and
the deterministic decision model; a bad citation must fall back to the
template with status ``rejected``.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

import httpx
import pytest
from support import ScriptedProvider, TokenFactory, World, build, citing

from insights_api.contracts import (
    Claim,
    EvidenceRecord,
    NarrativeContext,
    NarrativeDraft,
)
from insights_api.services import profiles as profile_service


async def build_orchard(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World
) -> dict[str, Any]:
    response = await build(api, tokens, "orchard-analyst", world.orchard_dataset["id"])
    assert response.status_code == 201, response.text
    return dict(response.json())


def assert_fell_back(profile: Mapping[str, Any], failed_check: str) -> None:
    narrative = profile["narrative"]
    assert narrative["source"] == "template"
    assert narrative["provider"] == "scripted"
    assert narrative["validation"]["status"] == "rejected"
    assert narrative["validation"]["reasons"]
    assert narrative["validation"]["checks"][-1] == {
        **narrative["validation"]["checks"][-1],
        "name": failed_check,
        "passed": False,
    }
    assert narrative["provenance"]["tier"] == "computed"
    own_ids = {e["id"] for e in profile["evidence"] if not e["suppressed"]}
    for claim in narrative["claims"]:
        assert set(claim["evidence_ids"]) <= own_ids


def first_shown_evidence(profile: Mapping[str, Any]) -> str:
    return str(next(e["id"] for e in profile["evidence"] if not e["suppressed"]))


async def test_citing_a_nonexistent_id_is_rejected(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World, provider: ScriptedProvider
) -> None:
    provider.script = citing(str(uuid.uuid4()))
    assert_fell_back(await build_orchard(api, tokens, world), "citations_exist")


async def test_citing_another_tenants_evidence_is_rejected(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World, provider: ScriptedProvider
) -> None:
    provider.script = citing(first_shown_evidence(world.harbor_profile))
    assert_fell_back(await build_orchard(api, tokens, world), "citations_exist")


async def test_citing_another_profiles_evidence_is_rejected(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World, provider: ScriptedProvider
) -> None:
    provider.script = citing(first_shown_evidence(world.orchard_profile))
    assert_fell_back(await build_orchard(api, tokens, world), "citations_exist")


async def test_citing_suppressed_evidence_is_rejected(
    api: httpx.AsyncClient,
    tokens: TokenFactory,
    world: World,
    provider: ScriptedProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not any(e["suppressed"] for e in world.orchard_profile["evidence"]):
        pytest.fail("the Orchard demo data should produce at least one suppressed trait")

    # A spy that records the allowed set (suppressed records are in it but are
    # never shown to the provider) and otherwise calls the real validator.
    allowed: dict[str, EvidenceRecord] = {}
    real = profile_service.write_validated_narrative

    async def spy(context: NarrativeContext, **kwargs: Any) -> Any:
        allowed.update(kwargs["allowed"])
        return await real(context, **kwargs)

    def cite_suppressed(_context: NarrativeContext) -> NarrativeDraft:
        suppressed = next(i for i, record in allowed.items() if record.suppressed)
        return NarrativeDraft(claims=(Claim("A small group stands out.", (suppressed,)),))

    monkeypatch.setattr(profile_service, "write_validated_narrative", spy)
    provider.script = cite_suppressed
    assert_fell_back(await build_orchard(api, tokens, world), "citations_exist")


async def test_faithful_provider_passes(
    api: httpx.AsyncClient, tokens: TokenFactory, world: World, provider: ScriptedProvider
) -> None:
    def faithful(context: NarrativeContext) -> NarrativeDraft:
        record = context.evidence[0]
        return NarrativeDraft(
            claims=(Claim("This finding is backed by its evidence record.", (record.id,)),)
        )

    provider.script = faithful
    profile = await build_orchard(api, tokens, world)
    narrative = profile["narrative"]
    assert narrative["source"] == "llm", narrative
    assert narrative["validation"]["status"] == "passed"
    assert [c["name"] for c in narrative["validation"]["checks"]] == [
        "shape",
        "citations_exist",
        "numbers_match",
        "claims_supported",
    ]
    assert narrative["provenance"] == {
        **narrative["provenance"],
        "tier": "generated",
        "method": "scripted",
    }
    assert narrative["claims"][0]["evidence_ids"][0] in {e["id"] for e in profile["evidence"]}
