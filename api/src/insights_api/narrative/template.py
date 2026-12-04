"""Fixed-wording summary built straight from the evidence.

This is the fallback whenever a provider's text is rejected, so it must always
pass the computed checks: every sentence cites the record it reads from, and
every number is formatted from that record's own values.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from insights_api.contracts import (
    Claim,
    EvidenceKind,
    EvidenceRecord,
    NarrativeContext,
    NarrativeDraft,
    Number,
)

MAX_TRAIT_SENTENCES = 2


def _num(values: Mapping[str, Number | str], key: str) -> float | None:
    value = values.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _cohort(record: EvidenceRecord) -> str | None:
    total = _num(record.values, "total_customers")
    valuable = _num(record.values, "valuable_customers")
    top = _num(record.values, "top_share")
    if total is None or valuable is None or top is None:
        return None
    sentence = (
        f"The most valuable group is the top {top:.0%} of customers by spend: "
        f"{valuable:,.0f} of {total:,.0f} customers."
    )
    share = _num(record.values, "share_of_spend")
    if share is not None:
        sentence = sentence[:-1] + f", accounting for {share:.0%} of spend before the cutoff."
    return sentence


def _trait(record: EvidenceRecord) -> str | None:
    share_valuable = _num(record.values, "share_valuable")
    share_all = _num(record.values, "share_all")
    lift = _num(record.values, "lift")
    if share_valuable is None or share_all is None or lift is None:
        return None
    return (
        f"{record.label}: true of {share_valuable:.0%} of the most valuable customers "
        f"against {share_all:.0%} of all customers, a lift of {lift:.1f}."
    )


def _holdout(record: EvidenceRecord) -> str | None:
    lift = _num(record.values, "lift")
    threshold = _num(record.values, "threshold")
    matched = _num(record.values, "matched_customers")
    if lift is None or threshold is None or matched is None:
        return None
    verdict = "passes" if lift >= threshold else "does not pass"
    return (
        f"On held-out history, the {matched:,.0f} customers who fit the profile reached a lift "
        f"of {lift:.2f}, which {verdict} the required {threshold:.2f}."
    )


def _comparison(record: EvidenceRecord) -> str | None:
    rule = _num(record.values, "baseline_precision_at_k")
    model = _num(record.values, "challenger_precision_at_k")
    if rule is None or model is None:
        return None
    chosen = "the fitted model" if record.values.get("method") == "learned" else "the simple rule"
    return (
        f"For promising recent customers, the fitted model's precision was {model:.2f} against "
        f"{rule:.2f} for the simple rule, so {chosen} is used."
    )


_WRITERS: dict[EvidenceKind, Callable[[EvidenceRecord], str | None]] = {
    EvidenceKind.COHORT: _cohort,
    EvidenceKind.HOLDOUT: _holdout,
    EvidenceKind.MODEL_COMPARISON: _comparison,
}


def template_narrative(context: NarrativeContext) -> NarrativeDraft:
    """Cohort, the strongest traits, the holdout result and the model comparison, in that order."""
    usable = [record for record in context.evidence if not record.suppressed]
    traits = sorted(
        (r for r in usable if r.kind is EvidenceKind.TRAIT and _num(r.values, "lift") is not None),
        key=lambda r: -(_num(r.values, "lift") or 0.0),
    )[:MAX_TRAIT_SENTENCES]
    ordered = (
        [r for r in usable if r.kind is EvidenceKind.COHORT]
        + traits
        + [r for r in usable if r.kind is EvidenceKind.HOLDOUT]
        + [r for r in usable if r.kind is EvidenceKind.MODEL_COMPARISON]
    )
    claims = []
    for record in ordered:
        writer = _trait if record.kind is EvidenceKind.TRAIT else _WRITERS[record.kind]
        text = writer(record)
        if text is not None:
            claims.append(Claim(text=text, evidence_ids=(record.id,)))
    return NarrativeDraft(claims=tuple(claims))
