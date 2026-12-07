"""How well one customer fits the profile, in plain statements that cite evidence.

This is set arithmetic over traits the profile already validated, so it is
``Tier.COMPUTED``: no model is consulted to describe a single customer. Only
traits that mark out valuable customers count: those not withheld for a small
group and more common among the most valuable customers than among all (lift
above 1), the same traits the holdout test draws on. A trait valuable
customers have *less* often than others is no sign of fit.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from insights_api.contracts import CustomerScore, Provenance, Tier, TraitResult

LOW_BELOW = 34
MEDIUM_BELOW = 67
MAX_TRAIT_CLAIMS = 3


@dataclass(frozen=True, slots=True)
class CustomerClaim:
    text: str
    evidence_keys: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CustomerInsight:
    score: int  # 0..100: share of the fit traits (see counts_toward_fit) the customer matches
    band: str  # "low" | "medium" | "high"
    claims: tuple[CustomerClaim, ...]
    provenance: Provenance


FIT_EXPLANATION = (
    "Share of the profile's traits this customer matches, counting only traits that are more "
    "common among the most valuable customers than among all customers (lift above 1) and "
    "not withheld for a small group; no model is used."
)


def counts_toward_fit(trait: TraitResult) -> bool:
    """A trait that marks out valuable customers: not withheld, and lift above 1."""
    return not trait.suppressed and trait.lift > 1.0


def band_for(score: int) -> str:
    if score < LOW_BELOW:
        return "low"
    return "medium" if score < MEDIUM_BELOW else "high"


def customer_insight(customer: CustomerScore, traits: Sequence[TraitResult]) -> CustomerInsight:
    """Score = matched / available fit traits, with one claim per match.

    Withheld traits and traits with lift at or below 1 never count. The summary
    claim cites every available trait, since the denominator rests on all of
    them; each trait claim cites only its own evidence.
    """
    available = [t for t in traits if counts_toward_fit(t)]
    matched = [t for t in available if t.key in set(customer.matched_trait_keys)]
    score = round(100 * len(matched) / len(available)) if available else 0
    provenance = Provenance(
        tier=Tier.COMPUTED,
        method="trait_match_share",
        detail=FIT_EXPLANATION,
    )
    if not available:
        return CustomerInsight(score, band_for(score), (), provenance)

    claims = [
        CustomerClaim(
            text=f"Matches {len(matched)} of the {len(available)} profile traits.",
            evidence_keys=tuple(t.evidence_key for t in available),
        )
    ]
    for trait in sorted(matched, key=lambda t: (-t.lift, t.key))[:MAX_TRAIT_CLAIMS]:
        claims.append(
            CustomerClaim(
                text=(
                    f"{trait.label}: {trait.share_valuable:.0%} of the most valuable "
                    f"customers share this, against {trait.share_all:.0%} of all customers "
                    f"({trait.lift:.1f}x)."
                ),
                evidence_keys=(trait.evidence_key,),
            )
        )
    return CustomerInsight(score, band_for(score), tuple(claims), provenance)
