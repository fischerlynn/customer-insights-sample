"""Offline narrative providers: deterministic, no network, no model.

``stub`` is the default so the whole product works without any API key.
``stub_unfaithful`` exists only to demonstrate the guardrail: it cites an
evidence id that does not exist, and the validator must reject it.
"""

from __future__ import annotations

from insights_api.contracts import (
    Claim,
    EvidenceKind,
    EvidenceRecord,
    NarrativeContext,
    NarrativeDraft,
)

MAX_SENTENCES = 5
UNKNOWN_EVIDENCE_ID = "00000000-0000-4000-8000-000000000000"


def _value(record: EvidenceRecord, key: str) -> float:
    value = record.values.get(key, 0)
    return float(value) if isinstance(value, int | float) else 0.0


def _sentence(record: EvidenceRecord) -> str:
    if record.kind is EvidenceKind.COHORT:
        return (
            f"{_value(record, 'valuable_customers'):,.0f} customers make up the most valuable "
            f"top {_value(record, 'top_share'):.0%}."
        )
    if record.kind is EvidenceKind.TRAIT:
        return (
            f"Among them, '{record.label}' is {_value(record, 'lift'):.1f} times as common as "
            f"in the customer base overall ({_value(record, 'share_valuable'):.0%} against "
            f"{_value(record, 'share_all'):.0%})."
        )
    if record.kind is EvidenceKind.HOLDOUT:
        return (
            "Tested on later purchases it had not seen, the profile picked out high-value "
            f"customers at {_value(record, 'lift'):.1f} times the base rate."
        )
    return (
        f"Ranking recent customers, the model scored a precision of "
        f"{_value(record, 'challenger_precision_at_k'):.2f} and the rule "
        f"{_value(record, 'baseline_precision_at_k'):.2f}."
    )


def _pick(context: NarrativeContext) -> list[EvidenceRecord]:
    usable = [r for r in context.evidence if not r.suppressed and r.values]
    traits = [r for r in usable if r.kind is EvidenceKind.TRAIT][:2]
    others = {
        kind: [r for r in usable if r.kind is kind][:1]
        for kind in (EvidenceKind.COHORT, EvidenceKind.HOLDOUT, EvidenceKind.MODEL_COMPARISON)
    }
    ordered = (
        others[EvidenceKind.COHORT]
        + traits
        + others[EvidenceKind.HOLDOUT]
        + others[EvidenceKind.MODEL_COMPARISON]
    )
    return ordered[:MAX_SENTENCES]


class StubProvider:
    """Writes 3-5 short sentences, one per evidence record, each citing that record."""

    name = "stub"

    async def generate(self, context: NarrativeContext) -> NarrativeDraft:
        return NarrativeDraft(tuple(Claim(_sentence(r), (r.id,)) for r in _pick(context)))


class UnfaithfulStubProvider(StubProvider):
    """Same as the stub, except one claim cites an id that is not in the evidence."""

    name = "stub_unfaithful"

    async def generate(self, context: NarrativeContext) -> NarrativeDraft:
        draft = await super().generate(context)
        if not draft.claims:
            return draft
        first, *rest = draft.claims
        return NarrativeDraft(
            (Claim(first.text, (*first.evidence_ids, UNKNOWN_EVIDENCE_ID)), *rest)
        )
