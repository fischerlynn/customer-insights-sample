"""Assemble the profile: cohort, traits, holdout test, promising scorer, customer scores."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime, timedelta

import numpy as np

from insights_api.analytics.features import Snapshot, model_matrix, snapshot, window_spend
from insights_api.analytics.frame import BoolArray, Frame, build_frame, to_day
from insights_api.analytics.holdout import run_holdout
from insights_api.analytics.insight import counts_toward_fit
from insights_api.analytics.promising import (
    PromisingOutcome,
    compare_scorers,
    recent_customers,
    rule_scores,
)
from insights_api.analytics.ranking import top_fraction_mask
from insights_api.analytics.traits import TraitDefinition, catalogue, evaluate_traits
from insights_api.contracts import (
    CustomerScore,
    EvidenceDraft,
    EvidenceKind,
    ProfileParams,
    ProfileResult,
    PromisingMethod,
    TraitResult,
    TransactionRow,
)

COHORT_KEY = "cohort:valuable"
DEFAULT_PARAMS = ProfileParams()  # frozen, so one shared default instance is safe


def build_profile(
    rows: Sequence[TransactionRow], params: ProfileParams = DEFAULT_PARAMS
) -> ProfileResult:
    """Build the valuable-customer profile and test it on the held-out window.

    Windows: the data ends at the first midnight (UTC) after the last purchase.
    The last ``holdout_days`` before that are held out; everything earlier
    builds the profile. Deterministic for a given input and ``params.seed``.
    """
    frame = build_frame(rows)
    spans = _purchase_spans(rows)
    last = max(span[1] for span in spans.values())
    end_dt = last.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    cutoff_dt = end_dt - timedelta(days=params.holdout_days)
    end, cutoff = to_day(end_dt), to_day(cutoff_dt)

    at_cutoff = snapshot(frame, cutoff)
    population = at_cutoff.known
    valuable = np.zeros(frame.n_customers, dtype=bool)
    valuable[population] = top_fraction_mask(
        at_cutoff.spend[population], 1 - params.valuable_quantile
    )

    definitions = catalogue(frame, at_cutoff)
    by_key = {definition.key: definition for definition in definitions}
    traits, trait_evidence = evaluate_traits(
        definitions, at_cutoff, valuable, min_cell=params.min_cell
    )
    holdout, holdout_evidence = run_holdout(
        at_cutoff, by_key, traits, window_spend(frame, cutoff, end), params
    )
    promising = compare_scorers(frame, cutoff, params)
    cohort_definition, cohort_evidence = _cohort(at_cutoff, valuable, params)

    return ProfileResult(
        observation_start=min(span[0] for span in spans.values()),
        cutoff=cutoff_dt,
        holdout_end=end_dt,
        total_customers=int(population.sum()),
        valuable_customers=int(valuable.sum()),
        cohort_definition=cohort_definition,
        cohort_evidence_key=COHORT_KEY,
        traits=traits,
        holdout=holdout,
        promising=promising.comparison,
        evidence=(cohort_evidence, *trait_evidence, holdout_evidence, promising.evidence),
        customers=_score_customers(frame, spans, end, traits, by_key, promising, params),
    )


def _cohort(
    snap: Snapshot, valuable: BoolArray, params: ProfileParams
) -> tuple[str, EvidenceDraft]:
    top_share = round(1 - params.valuable_quantile, 4)
    definition = f"The top {top_share:.0%} of customers by total spend before the cutoff."
    n_valuable = int(valuable.sum())
    total_spend = float(snap.spend[snap.known].sum())
    suppressed = n_valuable < params.min_cell
    values: dict[str, float | int | str] = (
        {}
        if suppressed
        else {
            "total_customers": int(snap.known.sum()),
            "valuable_customers": n_valuable,
            "top_share": top_share,
            "share_of_spend": float(snap.spend[valuable].sum()) / total_spend
            if total_spend
            else 0.0,
        }
    )
    evidence = EvidenceDraft(
        COHORT_KEY,
        EvidenceKind.COHORT,
        "Most valuable customers",
        values,
        n=None if suppressed else n_valuable,
        suppressed=suppressed,
    )
    return definition, evidence


def _purchase_spans(rows: Sequence[TransactionRow]) -> dict[str, tuple[datetime, datetime]]:
    """Exact first and last purchase per customer, taken from the rows rather than float days."""
    spans: dict[str, tuple[datetime, datetime]] = {}
    for row in rows:
        current = spans.get(row.customer_ref)
        if current is None:
            spans[row.customer_ref] = (row.occurred_at, row.occurred_at)
        else:
            spans[row.customer_ref] = (
                min(current[0], row.occurred_at),
                max(current[1], row.occurred_at),
            )
    return spans


def _score_customers(
    frame: Frame,
    spans: dict[str, tuple[datetime, datetime]],
    end: float,
    traits: tuple[TraitResult, ...],
    definitions: dict[str, TraitDefinition],
    promising: PromisingOutcome,
    params: ProfileParams,
) -> tuple[CustomerScore, ...]:
    """Score every customer as of the end of the data with the frozen trait definitions."""
    snap = snapshot(frame, end)
    valuable = top_fraction_mask(snap.spend, 1 - params.valuable_quantile)

    recent = recent_customers(snap, params.promising_tenure_days)
    scores = np.full(frame.n_customers, np.nan)
    if len(recent):
        if promising.comparison.method is PromisingMethod.LEARNED and promising.model is not None:
            scores[recent] = promising.model.predict_proba(model_matrix(snap, recent))[:, 1]
        else:
            scores[recent] = rule_scores(snap, recent)
    flagged = np.zeros(frame.n_customers, dtype=bool)
    if len(recent):
        top = top_fraction_mask(scores[recent], params.promising_top_fraction)
        flagged[recent[top]] = True

    active = [t for t in traits if counts_toward_fit(t)]
    matches = {t.key: definitions[t.key].test(snap) for t in active}
    customers = []
    for index, ref in enumerate(frame.refs):
        segments = tuple(
            name
            for name, on in (("valuable", valuable[index]), ("promising", flagged[index]))
            if on
        )
        score = scores[index]
        customers.append(
            CustomerScore(
                customer_ref=ref,
                segments=segments,
                orders=int(snap.orders[index]),
                total_spend_cents=int(snap.spend[index]),
                first_purchase_at=spans[ref][0],
                last_purchase_at=spans[ref][1],
                promising_score=None if math.isnan(score) else float(score),
                matched_trait_keys=tuple(t.key for t in active if matches[t.key][index]),
                features=snap.readable(index),
            )
        )
    return tuple(customers)
