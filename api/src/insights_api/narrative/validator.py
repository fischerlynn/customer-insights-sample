"""Validate a provider's narrative before anyone sees it, and fail closed.

Checks run cheapest first and stop at the first failure:

1. ``shape`` (computed): a sensible number of non-empty, short claims.
2. ``citations_exist`` (computed): every claim cites at least one id, and every
   id is in the allowed set for this profile and tenant and is not suppressed.
3. ``numbers_match`` (computed): every number in a sentence appears in a record
   that sentence cites.
4. ``claims_supported`` (the decision model's tier): a narrow yes/no on each
   claim against only the records it cites.

Any failure, provider error, timeout or decision-model error returns the
template with ``status=REJECTED``. The function itself never raises for those.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence

from insights_api.contracts import (
    Claim,
    DecisionModel,
    EvidenceRecord,
    NarrativeContext,
    NarrativeDraft,
    NarrativeProvider,
    NarrativeSource,
    Tier,
    ValidatedNarrative,
    ValidationCheck,
    ValidationStatus,
)
from insights_api.narrative.numbers import unmatched_numbers
from insights_api.narrative.template import template_narrative

MAX_CLAIMS = 8
MAX_CLAIM_CHARS = 400
PROVIDER_TIMEOUT_SECONDS = 60.0
DECISION_TIMEOUT_SECONDS = 30.0


class _Rejected(Exception):
    """Internal: a check failed; carries the check record and the reason."""

    def __init__(self, check: ValidationCheck, reason: str) -> None:
        super().__init__(reason)
        self.check = check
        self.reason = reason


async def write_validated_narrative(
    context: NarrativeContext,
    *,
    provider: NarrativeProvider,
    decision_model: DecisionModel,
    allowed: Mapping[str, EvidenceRecord],
    provider_timeout: float = PROVIDER_TIMEOUT_SECONDS,
    decision_timeout: float = DECISION_TIMEOUT_SECONDS,
) -> ValidatedNarrative:
    citable = [r for r in context.evidence if not r.suppressed and r.id in allowed]
    if not citable or not any(not r.suppressed for r in allowed.values()):
        return ValidatedNarrative(
            source=NarrativeSource.TEMPLATE,
            provider=provider.name,
            claims=(),
            status=ValidationStatus.SKIPPED,
            checks=(),
            reasons=("No citable evidence; nothing to summarise.",),
        )
    safe_context = NarrativeContext(evidence=citable, facts=context.facts)
    fallback = template_narrative(safe_context).claims

    try:
        async with asyncio.timeout(provider_timeout):
            draft = await provider.generate(safe_context)
    except TimeoutError:
        return _rejected(
            provider.name, fallback, (), f"Provider timed out after {provider_timeout:g}s."
        )
    except Exception as exc:  # any provider failure must fall back, never propagate
        return _rejected(provider.name, fallback, (), f"Provider failed: {type(exc).__name__}.")

    checks: list[ValidationCheck] = []
    try:
        checks.append(_check_shape(draft))
        checks.append(_check_citations(draft, allowed))
        checks.append(_check_numbers(draft, allowed))
        checks.append(await _check_supported(draft, allowed, decision_model, decision_timeout))
    except _Rejected as rejection:
        return _rejected(provider.name, fallback, (*checks, rejection.check), rejection.reason)

    return ValidatedNarrative(
        source=NarrativeSource.LLM,
        provider=provider.name,
        claims=draft.claims,
        status=ValidationStatus.PASSED,
        checks=tuple(checks),
        reasons=(),
    )


def _rejected(
    provider: str, fallback: tuple[Claim, ...], checks: Sequence[ValidationCheck], reason: str
) -> ValidatedNarrative:
    return ValidatedNarrative(
        source=NarrativeSource.TEMPLATE,
        provider=provider,
        claims=fallback,
        status=ValidationStatus.REJECTED,
        checks=tuple(checks),
        reasons=(reason,),
    )


def _fail(name: str, tier: Tier, reason: str) -> _Rejected:
    return _Rejected(ValidationCheck(name, passed=False, tier=tier, detail=reason), reason)


def _check_shape(draft: NarrativeDraft) -> ValidationCheck:
    name = "shape"
    if not draft.claims:
        raise _fail(name, Tier.COMPUTED, "The provider returned no claims.")
    if len(draft.claims) > MAX_CLAIMS:
        raise _fail(name, Tier.COMPUTED, f"The provider returned more than {MAX_CLAIMS} claims.")
    for position, claim in enumerate(draft.claims, 1):
        if not claim.text.strip():
            raise _fail(name, Tier.COMPUTED, f"Claim {position} is empty.")
        if len(claim.text) > MAX_CLAIM_CHARS:
            raise _fail(
                name,
                Tier.COMPUTED,
                f"Claim {position} is longer than {MAX_CLAIM_CHARS} characters.",
            )
    return ValidationCheck(
        name, passed=True, tier=Tier.COMPUTED, detail=f"{len(draft.claims)} claims."
    )


def _check_citations(
    draft: NarrativeDraft, allowed: Mapping[str, EvidenceRecord]
) -> ValidationCheck:
    name = "citations_exist"
    for position, claim in enumerate(draft.claims, 1):
        if not claim.evidence_ids:
            raise _fail(name, Tier.COMPUTED, f"Claim {position} cites no evidence.")
        for evidence_id in claim.evidence_ids:
            record = allowed.get(evidence_id)
            if record is None:
                raise _fail(
                    name, Tier.COMPUTED, f"Claim {position} cites evidence that does not exist."
                )
            if record.suppressed:
                raise _fail(name, Tier.COMPUTED, f"Claim {position} cites suppressed evidence.")
    return ValidationCheck(
        name,
        passed=True,
        tier=Tier.COMPUTED,
        detail="Every claim cites known, non-suppressed evidence.",
    )


def _check_numbers(draft: NarrativeDraft, allowed: Mapping[str, EvidenceRecord]) -> ValidationCheck:
    name = "numbers_match"
    for position, claim in enumerate(draft.claims, 1):
        missing = unmatched_numbers(claim.text, _cited(claim, allowed))
        if missing:
            raise _fail(
                name,
                Tier.COMPUTED,
                f"Claim {position} states {len(missing)} number(s) "
                "not found in its cited evidence.",
            )
    return ValidationCheck(
        name,
        passed=True,
        tier=Tier.COMPUTED,
        detail="Every number matches a value in the evidence it cites.",
    )


async def _check_supported(
    draft: NarrativeDraft,
    allowed: Mapping[str, EvidenceRecord],
    decision_model: DecisionModel,
    seconds_per_claim: float,
) -> ValidationCheck:
    name = "claims_supported"
    tier = decision_model.tier
    for position, claim in enumerate(draft.claims, 1):
        try:
            async with asyncio.timeout(seconds_per_claim):
                judgement = await decision_model.is_supported(claim.text, _cited(claim, allowed))
        except TimeoutError:
            raise _fail(name, tier, f"Decision model timed out on claim {position}.") from None
        except Exception as exc:  # a decision-model failure must fail closed
            raise _fail(
                name, tier, f"Decision model failed on claim {position}: {type(exc).__name__}."
            ) from None
        if not judgement.supported:
            raise _fail(
                name,
                tier,
                f"Decision model ({decision_model.name}) judged claim {position} "
                f"unsupported (score {judgement.score:.2f}).",
            )
    return ValidationCheck(
        name, passed=True, tier=tier, detail=f"{decision_model.name} judged every claim supported."
    )


def _cited(claim: Claim, allowed: Mapping[str, EvidenceRecord]) -> list[EvidenceRecord]:
    return [allowed[i] for i in claim.evidence_ids if i in allowed]
