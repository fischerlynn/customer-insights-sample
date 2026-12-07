"""Test the profile on history it has not seen.

The profile is built from purchases before the cutoff. Here we ask whether
customers who *fit* it then (match enough of its top traits) were more likely
to be high-value *after* the cutoff than customers in general. If not, the
profile describes the past but does not generalise, and it may not be
published.
"""

from __future__ import annotations

import numpy as np

from insights_api.analytics.features import Snapshot
from insights_api.analytics.frame import FloatArray
from insights_api.analytics.insight import counts_toward_fit
from insights_api.analytics.ranking import high_value_outcome
from insights_api.analytics.traits import TraitDefinition
from insights_api.contracts import (
    EvidenceDraft,
    EvidenceKind,
    HoldoutResult,
    ProfileParams,
    TraitResult,
)

HOLDOUT_KEY = "holdout:lift"
PROFILE_TRAIT_COUNT = 3  # the profile is the top three non-suppressed traits with lift above 1


def profile_traits(traits: tuple[TraitResult, ...]) -> tuple[TraitResult, ...]:
    usable = [t for t in traits if counts_toward_fit(t)]
    return tuple(usable[:PROFILE_TRAIT_COUNT])


def run_holdout(
    snap: Snapshot,
    definitions: dict[str, TraitDefinition],
    traits: tuple[TraitResult, ...],
    holdout_spend: FloatArray,
    params: ProfileParams,
) -> tuple[HoldoutResult, EvidenceDraft]:
    chosen = profile_traits(traits)
    population = np.flatnonzero(snap.known)
    outcome = high_value_outcome(holdout_spend[population], params.valuable_quantile)
    if len(chosen) < params.profile_min_traits or len(population) == 0:
        matched = np.zeros(len(population), dtype=bool)
    else:
        hits = sum(definitions[t.key].test(snap)[population].astype(int) for t in chosen)
        matched = np.asarray(hits >= params.profile_min_traits, dtype=bool)

    n_matched = int(matched.sum())
    rate_all = float(outcome.mean()) if len(outcome) else 0.0
    rate_matched = float(outcome[matched].mean()) if n_matched else 0.0
    lift = rate_matched / rate_all if rate_all else 0.0
    passed = n_matched >= params.min_cell and lift >= params.holdout_lift_threshold
    result = HoldoutResult(
        evidence_key=HOLDOUT_KEY,
        passed=passed,
        value=lift,
        threshold=params.holdout_lift_threshold,
        matched_customers=n_matched,
        outcome_rate_matched=rate_matched,
        outcome_rate_all=rate_all,
    )
    suppressed = n_matched < params.min_cell
    label = (
        f"Customers matching at least {params.profile_min_traits} of the top {len(chosen)} traits "
        f"before the cutoff, compared with everyone, on the following {params.holdout_days} days"
    )
    values: dict[str, float | int | str] = (
        {}
        if suppressed
        else {
            "lift": lift,
            "threshold": params.holdout_lift_threshold,
            "matched_customers": n_matched,
            "evaluated_customers": len(population),
            "outcome_rate_matched": rate_matched,
            "outcome_rate_all": rate_all,
            "high_value_matched": int(outcome[matched].sum()),
            "passed": "yes" if passed else "no",
            "traits_used": ", ".join(t.key for t in chosen),
        }
    )
    evidence = EvidenceDraft(
        HOLDOUT_KEY,
        EvidenceKind.HOLDOUT,
        label,
        values,
        n=None if suppressed else n_matched,
        suppressed=suppressed,
    )
    return result, evidence
