"""The fixed catalogue of binary traits and their share/lift arithmetic.

A trait is a plain statement about a customer ("bought in 3 or more
categories") that is either true or false. Keeping the catalogue fixed and the
statements binary is what makes every number in the profile checkable by hand:
share = count / group size, lift = share among valuable / share among all.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from insights_api.analytics.features import EARLY_DAYS, Snapshot
from insights_api.analytics.frame import BoolArray, Frame
from insights_api.contracts import EvidenceDraft, EvidenceKind, TraitResult

MAX_CHANNEL_TRAITS = 6  # keeps the catalogue small when a file has many channel codes


@dataclass(frozen=True, slots=True)
class TraitDefinition:
    key: str
    label: str
    threshold: float  # the number inside the statement, kept so a reader can check it
    test: Callable[[Snapshot], BoolArray]


def catalogue(frame: Frame, reference: Snapshot) -> tuple[TraitDefinition, ...]:
    """Instantiate the catalogue for one dataset.

    The only data-dependent threshold is the median average order, taken at
    the profile snapshot and then frozen, so the same definition is applied
    when customers are scored later.
    """
    known = reference.known
    median_basket = float(np.median(reference.avg_order[known])) if known.any() else 0.0
    definitions = [
        TraitDefinition(
            "multi_category",
            "Bought in 3 or more categories",
            3,
            lambda s: s.distinct_categories >= 3,
        ),
        TraitDefinition(
            "early_repeat",
            f"Bought 2 or more times in their first {EARLY_DAYS} days",
            2,
            lambda s: s.early_orders >= 2,
        ),
        TraitDefinition(
            "early_breadth",
            f"Bought in 2 or more categories in their first {EARLY_DAYS} days",
            2,
            lambda s: s.early_categories >= 2,
        ),
        TraitDefinition("frequent", "Placed 6 or more orders", 6, lambda s: s.orders >= 6),
        TraitDefinition(
            "recent", "Bought in the last 60 days", 60, lambda s: s.known & (s.recency <= 60)
        ),
        TraitDefinition(
            "long_tenure", "First bought at least 365 days ago", 365, lambda s: s.tenure >= 365
        ),
        TraitDefinition(
            "high_basket",
            "Average order above the median of all customers",
            median_basket,
            lambda s: s.avg_order > median_basket,
        ),
        TraitDefinition(
            "multi_channel",
            "Bought through 2 or more channels",
            2,
            lambda s: s.distinct_channels >= 2,
        ),
    ]
    usage = (
        reference.channel_share[known].sum(axis=0) if known.any() else np.zeros(len(frame.channels))
    )
    for position in np.argsort(-usage, kind="stable")[:MAX_CHANNEL_TRAITS]:
        channel = frame.channels[int(position)]
        definitions.append(
            TraitDefinition(
                f"channel_majority:{channel}",
                f"Placed most orders through the {channel} channel",
                0.5,
                _channel_majority(int(position)),
            )
        )
    return tuple(definitions)


def _channel_majority(position: int) -> Callable[[Snapshot], BoolArray]:
    def test(snap: Snapshot) -> BoolArray:
        return np.asarray(snap.channel_share[:, position] > 0.5, dtype=bool)

    return test


def evaluate_traits(
    definitions: tuple[TraitDefinition, ...],
    snap: Snapshot,
    valuable: BoolArray,
    *,
    min_cell: int,
) -> tuple[tuple[TraitResult, ...], tuple[EvidenceDraft, ...]]:
    """Share, lift and group sizes for every trait; suppress any under ``min_cell`` customers.

    Suppressed traits keep their key and label but every number is zeroed, so
    nothing about a small group can leak through the result or its evidence.
    Order: non-suppressed by lift (highest first), then suppressed, ties by key.
    """
    population = snap.known
    n_all_customers = int(population.sum())
    n_valuable_customers = int((valuable & population).sum())
    results: list[TraitResult] = []
    evidence: dict[str, EvidenceDraft] = {}
    for definition in definitions:
        has = definition.test(snap) & population
        n_all = int(has.sum())
        n_valuable = int((has & valuable).sum())
        evidence_key = f"trait:{definition.key}"
        suppressed = n_valuable < min_cell or n_all < min_cell
        if suppressed:
            results.append(
                TraitResult(
                    evidence_key,
                    definition.key,
                    definition.label,
                    0.0,
                    0.0,
                    0.0,
                    0,
                    0,
                    suppressed=True,
                )
            )
            evidence[evidence_key] = EvidenceDraft(
                evidence_key,
                EvidenceKind.TRAIT,
                definition.label,
                values={},
                n=None,
                suppressed=True,
            )
            continue
        share_valuable = n_valuable / n_valuable_customers if n_valuable_customers else 0.0
        share_all = n_all / n_all_customers if n_all_customers else 0.0
        lift = share_valuable / share_all if share_all else 0.0
        results.append(
            TraitResult(
                evidence_key,
                definition.key,
                definition.label,
                share_valuable,
                share_all,
                lift,
                n_valuable,
                n_all,
                suppressed=False,
            )
        )
        evidence[evidence_key] = EvidenceDraft(
            key=evidence_key,
            kind=EvidenceKind.TRAIT,
            label=definition.label,
            values={
                # Unrounded: the page rounds once, so a stored rounding would round twice.
                "share_valuable": share_valuable,
                "share_all": share_all,
                "lift": lift,
                "n_valuable": n_valuable,
                "n_all": n_all,
                "valuable_customers": n_valuable_customers,
                "total_customers": n_all_customers,
                "threshold": round(definition.threshold, 2),
            },
            n=n_valuable,
            suppressed=False,
        )
    results.sort(key=lambda t: (t.suppressed, -t.lift, t.key))
    return tuple(results), tuple(evidence[t.evidence_key] for t in results)
