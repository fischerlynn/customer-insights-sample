from __future__ import annotations

import asyncio
from collections.abc import Sequence

import pytest

from insights_api.contracts import (
    Claim,
    DecisionModel,
    EvidenceRecord,
    Judgement,
    NarrativeContext,
    NarrativeDraft,
    NarrativeProvider,
    NarrativeSource,
    Tier,
    ValidatedNarrative,
    ValidationStatus,
)
from insights_api.decisions import DeterministicDecisionModel
from insights_api.narrative import (
    StubProvider,
    UnfaithfulStubProvider,
    template_narrative,
    write_validated_narrative,
)
from insights_api.narrative.numbers import unmatched_numbers


class FixedProvider:
    name = "fixed"

    def __init__(self, *claims: Claim) -> None:
        self.claims = claims

    async def generate(self, context: NarrativeContext) -> NarrativeDraft:
        return NarrativeDraft(self.claims)


class BrokenProvider:
    name = "broken"

    async def generate(self, context: NarrativeContext) -> NarrativeDraft:
        raise ConnectionError("upstream down")


class SlowProvider:
    name = "slow"

    async def generate(self, context: NarrativeContext) -> NarrativeDraft:
        await asyncio.sleep(5)
        return NarrativeDraft(())


class FakeDecision:
    name = "fake"
    tier = Tier.DECISION

    def __init__(self, supported: bool = True, error: Exception | None = None) -> None:
        self.supported = supported
        self.error = error
        self.seen: list[tuple[str, list[str]]] = []

    async def is_supported(self, claim: str, evidence: Sequence[EvidenceRecord]) -> Judgement:
        self.seen.append((claim, [r.id for r in evidence]))
        if self.error is not None:
            raise self.error
        return Judgement(self.supported, 0.9 if self.supported else 0.1, None, self.name)


def context_of(evidence: dict[str, EvidenceRecord]) -> NarrativeContext:
    return NarrativeContext(evidence=[r for r in evidence.values() if not r.suppressed])


async def run(
    evidence: dict[str, EvidenceRecord],
    provider: NarrativeProvider,
    decision: DecisionModel | None = None,
) -> ValidatedNarrative:
    return await write_validated_narrative(
        context_of(evidence),
        provider=provider,
        decision_model=decision or DeterministicDecisionModel(),
        allowed=evidence,
        provider_timeout=0.2,
    )


GOOD = Claim(
    "Customers in 3 or more categories make up 62% of the valuable group (lift 3.4).", ("ev-trait",)
)


async def test_valid_text_passes_every_check(evidence: dict[str, EvidenceRecord]) -> None:
    decision = FakeDecision()
    result = await run(evidence, FixedProvider(GOOD), decision)
    assert result.status is ValidationStatus.PASSED and result.source is NarrativeSource.LLM
    assert result.claims == (GOOD,)
    assert [(c.name, c.tier) for c in result.checks] == [
        ("shape", Tier.COMPUTED),
        ("citations_exist", Tier.COMPUTED),
        ("numbers_match", Tier.COMPUTED),
        ("claims_supported", Tier.DECISION),
    ]
    assert decision.seen == [(GOOD.text, ["ev-trait"])]  # only the cited record is sent


def assert_rejected(
    result: ValidatedNarrative,
    failed_check: str | None,
    reason_part: str,
    evidence: dict[str, EvidenceRecord],
) -> None:
    assert result.status is ValidationStatus.REJECTED
    assert result.source is NarrativeSource.TEMPLATE
    assert result.claims == template_narrative(context_of(evidence)).claims
    assert any(reason_part in reason for reason in result.reasons)
    if failed_check is None:
        assert result.checks == ()
    else:
        assert result.checks[-1].name == failed_check and not result.checks[-1].passed


@pytest.mark.parametrize(
    ("claim", "check", "reason"),
    [
        (
            Claim("Valuable customers number 200.", ("ev-nope",)),
            "citations_exist",
            "does not exist",
        ),
        (Claim("Phone buyers stand out.", ("ev-small",)), "citations_exist", "suppressed"),
        (Claim("There are 200 valuable customers.", ()), "citations_exist", "cites no evidence"),
        (Claim("There are 250 valuable customers.", ("ev-cohort",)), "numbers_match", "number"),
        (
            Claim("The lift was 3.4.", ("ev-cohort",)),
            "numbers_match",
            "number",
        ),  # right number, wrong record
        (Claim("   ", ("ev-cohort",)), "shape", "empty"),
    ],
)
async def test_bad_claims_are_rejected(
    evidence: dict[str, EvidenceRecord], claim: Claim, check: str, reason: str
) -> None:
    assert_rejected(await run(evidence, FixedProvider(claim)), check, reason, evidence)


async def test_no_claims_is_a_shape_failure(evidence: dict[str, EvidenceRecord]) -> None:
    assert_rejected(await run(evidence, FixedProvider()), "shape", "no claims", evidence)


@pytest.mark.parametrize(
    "text",
    [
        "They hold 41% of spend.",  # 0.4132 as a rounded percentage
        "They hold 41.3% of spend.",
        "They are the top 10% of 2,000 customers: 200 people.",
        "They hold 0.41 of spend.",
    ],
)
async def test_numbers_match_with_rounding_and_percent(
    evidence: dict[str, EvidenceRecord], text: str
) -> None:
    result = await run(evidence, FixedProvider(Claim(text, ("ev-cohort",))))
    assert result.status is ValidationStatus.PASSED, result.reasons


async def test_provider_exception_falls_back(evidence: dict[str, EvidenceRecord]) -> None:
    assert_rejected(await run(evidence, BrokenProvider()), None, "ConnectionError", evidence)


async def test_provider_timeout_falls_back(evidence: dict[str, EvidenceRecord]) -> None:
    assert_rejected(await run(evidence, SlowProvider()), None, "timed out", evidence)


async def test_decision_model_saying_no(evidence: dict[str, EvidenceRecord]) -> None:
    result = await run(evidence, FixedProvider(GOOD), FakeDecision(supported=False))
    assert_rejected(result, "claims_supported", "unsupported", evidence)
    assert result.checks[-1].tier is Tier.DECISION


async def test_decision_model_raising(evidence: dict[str, EvidenceRecord]) -> None:
    result = await run(evidence, FixedProvider(GOOD), FakeDecision(error=RuntimeError("boom")))
    assert_rejected(result, "claims_supported", "RuntimeError", evidence)


async def test_no_evidence_skips(evidence: dict[str, EvidenceRecord]) -> None:
    only_suppressed = {"ev-small": evidence["ev-small"]}
    result = await write_validated_narrative(
        NarrativeContext(evidence=[]),
        provider=StubProvider(),
        decision_model=DeterministicDecisionModel(),
        allowed=only_suppressed,
    )
    assert result.status is ValidationStatus.SKIPPED and result.claims == ()
    assert result.source is NarrativeSource.TEMPLATE


async def test_stub_passes_and_unfaithful_stub_is_caught(
    evidence: dict[str, EvidenceRecord],
) -> None:
    assert (await run(evidence, StubProvider())).status is ValidationStatus.PASSED
    assert_rejected(
        await run(evidence, UnfaithfulStubProvider()), "citations_exist", "does not exist", evidence
    )


def test_template_is_always_valid(evidence: dict[str, EvidenceRecord]) -> None:
    claims = template_narrative(context_of(evidence)).claims
    assert len(claims) == 3
    for claim in claims:
        assert claim.evidence_ids and all(
            i in evidence and not evidence[i].suppressed for i in claim.evidence_ids
        )
        assert unmatched_numbers(claim.text, [evidence[i] for i in claim.evidence_ids]) == []
