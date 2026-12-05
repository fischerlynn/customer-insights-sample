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

Alongside the verdict it reports each draft sentence with the outcome of each
check for that sentence and the decision model's score. The report never
changes what is accepted: the cheap computed checks are re-read per sentence
(they have no side effects), and the decision model is asked exactly as often
as before; a check that did not run for a sentence is reported as not run.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from insights_api.contracts import (
    Claim,
    DecisionModel,
    EvidenceRecord,
    Judgement,
    NarrativeContext,
    NarrativeDraft,
    NarrativeProvider,
    NarrativeSource,
    SentenceCheck,
    SentenceReport,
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
    outcomes: dict[int, _Supported] = {}
    try:
        checks.append(_check_shape(draft))
        checks.append(_check_citations(draft, allowed))
        checks.append(_check_numbers(draft, allowed))
        checks.append(
            await _check_supported(draft, allowed, decision_model, decision_timeout, outcomes)
        )
    except _Rejected as rejection:
        return _rejected(
            provider.name,
            fallback,
            (*checks, rejection.check),
            rejection.reason,
            _sentence_reports(draft, allowed, decision_model, outcomes),
        )

    return ValidatedNarrative(
        source=NarrativeSource.LLM,
        provider=provider.name,
        claims=draft.claims,
        status=ValidationStatus.PASSED,
        checks=tuple(checks),
        reasons=(),
        sentences=_sentence_reports(draft, allowed, decision_model, outcomes),
    )


def _rejected(
    provider: str,
    fallback: tuple[Claim, ...],
    checks: Sequence[ValidationCheck],
    reason: str,
    sentences: tuple[SentenceReport, ...] = (),
) -> ValidatedNarrative:
    return ValidatedNarrative(
        source=NarrativeSource.TEMPLATE,
        provider=provider,
        claims=fallback,
        status=ValidationStatus.REJECTED,
        checks=tuple(checks),
        reasons=(reason,),
        sentences=sentences,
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
        problem = _shape_problem(claim, position)
        if problem:
            raise _fail(name, Tier.COMPUTED, problem)
    return ValidationCheck(
        name, passed=True, tier=Tier.COMPUTED, detail=f"{len(draft.claims)} claims."
    )


def _check_citations(
    draft: NarrativeDraft, allowed: Mapping[str, EvidenceRecord]
) -> ValidationCheck:
    name = "citations_exist"
    for position, claim in enumerate(draft.claims, 1):
        problem = _citation_problem(claim, position, allowed)
        if problem:
            raise _fail(name, Tier.COMPUTED, problem)
    return ValidationCheck(
        name,
        passed=True,
        tier=Tier.COMPUTED,
        detail="Every claim cites known, non-suppressed evidence.",
    )


def _check_numbers(draft: NarrativeDraft, allowed: Mapping[str, EvidenceRecord]) -> ValidationCheck:
    name = "numbers_match"
    for position, claim in enumerate(draft.claims, 1):
        problem = _numbers_problem(claim, position, allowed)
        if problem:
            raise _fail(name, Tier.COMPUTED, problem)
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
    outcomes: dict[int, _Supported],
) -> ValidationCheck:
    """``outcomes`` receives, by position, what the decision model said (or how it failed)."""
    name = "claims_supported"
    tier = decision_model.tier
    for position, claim in enumerate(draft.claims, 1):
        try:
            async with asyncio.timeout(seconds_per_claim):
                judgement = await decision_model.is_supported(claim.text, _cited(claim, allowed))
        except TimeoutError:
            reason = f"Decision model timed out on claim {position}."
            outcomes[position] = _Supported(None, reason)
            raise _fail(name, tier, reason) from None
        except Exception as exc:  # a decision-model failure must fail closed
            reason = f"Decision model failed on claim {position}: {type(exc).__name__}."
            outcomes[position] = _Supported(None, reason)
            raise _fail(name, tier, reason) from None
        outcomes[position] = _Supported(judgement, None)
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


# --- per-claim problems, shared by the checks and the per-sentence report -----


def _shape_problem(claim: Claim, position: int) -> str | None:
    if not claim.text.strip():
        return f"Claim {position} is empty."
    if len(claim.text) > MAX_CLAIM_CHARS:
        return f"Claim {position} is longer than {MAX_CLAIM_CHARS} characters."
    return None


def _citation_problem(
    claim: Claim, position: int, allowed: Mapping[str, EvidenceRecord]
) -> str | None:
    if not claim.evidence_ids:
        return f"Claim {position} cites no evidence."
    for evidence_id in claim.evidence_ids:
        record = allowed.get(evidence_id)
        if record is None:
            return f"Claim {position} cites evidence that does not exist."
        if record.suppressed:
            return f"Claim {position} cites suppressed evidence."
    return None


def _numbers_problem(
    claim: Claim, position: int, allowed: Mapping[str, EvidenceRecord]
) -> str | None:
    missing = unmatched_numbers(claim.text, _cited(claim, allowed))
    if missing:
        return f"Claim {position} states {len(missing)} number(s) not found in its cited evidence."
    return None


# --- the per-sentence report ----------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Supported:
    """The decision model's answer for one claim, or why there was none."""

    judgement: Judgement | None
    error: str | None


NOT_RUN = "Not run: the draft had already failed an earlier check."


def _computed(name: str, problem: str | None, ok: str) -> SentenceCheck:
    return SentenceCheck(name, passed=problem is None, detail=problem or ok)


def _sentence_reports(
    draft: NarrativeDraft,
    allowed: Mapping[str, EvidenceRecord],
    decision_model: DecisionModel,
    outcomes: Mapping[int, _Supported],
) -> tuple[SentenceReport, ...]:
    scored = decision_model.tier is Tier.DECISION
    reports: list[SentenceReport] = []
    for position, claim in enumerate(draft.claims, 1):
        outcome = outcomes.get(position)
        score: float | None = None
        if outcome is None:
            supported = SentenceCheck("claims_supported", passed=None, detail=NOT_RUN)
        elif outcome.judgement is None:
            supported = SentenceCheck("claims_supported", passed=False, detail=outcome.error)
        else:
            judgement = outcome.judgement
            score = judgement.score if scored else None
            supported = SentenceCheck(
                "claims_supported", passed=judgement.supported, detail=judgement.detail
            )
        reports.append(
            SentenceReport(
                text=claim.text,
                evidence_ids=tuple(claim.evidence_ids),
                checks=(
                    _computed("shape", _shape_problem(claim, position), "Non-empty and short."),
                    _computed(
                        "citations_exist",
                        _citation_problem(claim, position, allowed),
                        "Cites known, non-suppressed evidence.",
                    ),
                    _computed(
                        "numbers_match",
                        _numbers_problem(claim, position, allowed),
                        "Every number matches its cited evidence.",
                    ),
                    supported,
                ),
                decision_score=score,
            )
        )
    return tuple(reports)
