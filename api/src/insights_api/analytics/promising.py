"""Which recent customers look likely to become high-value?

Two scorers compete on history neither was fitted to:

* the **rule** (``Tier.COMPUTED``): the average of a customer's percentile
  ranks for recency, frequency and spend within the recent cohort. Anyone can
  recompute it in a spreadsheet.
* the **model** (``Tier.LEARNED``): a scaled logistic regression over the
  rule's inputs plus early-life behaviour (orders, categories and spend in the
  first 30 days), category breadth, tenure and channel mix.

Why logistic regression rather than gradient boosting: the training set is a
few hundred recent customers, where a linear model is far less prone to
over-fitting; it yields calibrated probabilities, so a Brier score is
meaningful; its coefficients can be read; and with the lbfgs solver it is
deterministic without tuning.

Protocol: fit the model on customers who were recent at an *earlier* snapshot
(labelled by what they spent in the window after it), then evaluate both
scorers on customers recent at the *later* snapshot (the profile cutoff),
labelled by the held-out window. The model is used only if its precision at k
beats the rule's by ``model_margin`` (relative). Otherwise the rule is used.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import StandardScaler

from insights_api.analytics.features import Snapshot, model_matrix, snapshot, window_spend
from insights_api.analytics.frame import BoolArray, FloatArray, Frame, IntArray
from insights_api.analytics.ranking import high_value_outcome, percentile_ranks, precision_at_k
from insights_api.contracts import (
    EvidenceDraft,
    EvidenceKind,
    ModelComparison,
    ProfileParams,
    PromisingMethod,
)

COMPARISON_KEY = "model_comparison:promising"
RULE_NAME = "recency_frequency_spend_rule"
MODEL_NAME = "logistic_regression"
MIN_POSITIVES = 5  # fewer positive examples than this and a fitted model is not worth trusting


@dataclass(frozen=True, slots=True)
class PromisingOutcome:
    comparison: ModelComparison
    evidence: EvidenceDraft
    model: Pipeline | None  # fitted on the earlier snapshot; None when it could not be fitted


def recent_customers(snap: Snapshot, tenure_days: int) -> IntArray:
    return np.flatnonzero(snap.known & (snap.tenure <= tenure_days)).astype(np.int64)


def rule_scores(snap: Snapshot, rows: IntArray) -> FloatArray:
    """Mean percentile rank of recency (more recent is better), frequency and spend."""
    if len(rows) == 0:
        return np.zeros(0)
    recency = percentile_ranks(-snap.recency[rows])
    frequency = percentile_ranks(snap.orders[rows])
    spend = percentile_ranks(snap.spend[rows])
    return np.asarray((recency + frequency + spend) / 3, dtype=np.float64)


def _labels(frame: Frame, snap: Snapshot, rows: IntArray, params: ProfileParams) -> BoolArray:
    """High value in the window after the snapshot, judged against everyone known then."""
    spend = window_spend(frame, snap.at, snap.at + params.holdout_days)
    known = np.flatnonzero(snap.known)
    outcome = np.zeros(frame.n_customers, dtype=bool)
    outcome[known] = high_value_outcome(spend[known], params.valuable_quantile)
    return np.asarray(outcome[rows], dtype=bool)


def _fit(features: FloatArray, labels: BoolArray, seed: int) -> Pipeline:
    model = make_pipeline(
        StandardScaler(),
        LogisticRegression(C=1.0, max_iter=2000, random_state=seed),
    )
    model.fit(features, labels.astype(int))
    return model


def compare_scorers(frame: Frame, cutoff: float, params: ProfileParams) -> PromisingOutcome:
    train_snap = snapshot(frame, cutoff - params.holdout_days)
    eval_snap = snapshot(frame, cutoff)
    train_rows = recent_customers(train_snap, params.promising_tenure_days)
    eval_rows = recent_customers(eval_snap, params.promising_tenure_days)
    train_labels = _labels(frame, train_snap, train_rows, params)
    eval_labels = _labels(frame, eval_snap, eval_rows, params)
    k = max(1, math.ceil(params.promising_top_fraction * len(eval_rows)))

    baseline = precision_at_k(rule_scores(eval_snap, eval_rows), eval_labels, k)
    model: Pipeline | None = None
    challenger = 0.0
    brier: float | None = None
    positives = int(train_labels.sum())
    if len(eval_rows) < params.min_cell:
        reason = (
            f"Only {len(eval_rows)} recent customers to evaluate on (minimum {params.min_cell}); "
            "the rule is used."
        )
    elif positives < MIN_POSITIVES or positives == len(train_rows):
        reason = (
            f"The earlier snapshot had {positives} high-value recent customers out of "
            f"{len(train_rows)}, too few to fit a model; the rule is used."
        )
    else:
        model = _fit(model_matrix(train_snap, train_rows), train_labels, params.seed)
        probabilities = model.predict_proba(model_matrix(eval_snap, eval_rows))[:, 1]
        challenger = precision_at_k(probabilities, eval_labels, k)
        brier = float(np.mean((probabilities - eval_labels) ** 2))
        reason = _verdict(baseline, challenger, params.model_margin)

    learned = model is not None and _beats(baseline, challenger, params.model_margin)
    method = PromisingMethod.LEARNED if learned else PromisingMethod.COMPUTED
    comparison = ModelComparison(
        evidence_key=COMPARISON_KEY,
        method=method,
        reason=reason,
        k=k,
        baseline_name=RULE_NAME,
        baseline_precision_at_k=baseline,
        challenger_name=MODEL_NAME,
        challenger_precision_at_k=challenger,
        challenger_brier=brier,
        margin_required=params.model_margin,
        evaluated_customers=len(eval_rows),
    )
    return PromisingOutcome(
        comparison, _evidence(comparison, eval_labels, len(train_rows), params), model
    )


def _beats(baseline: float, challenger: float, margin: float) -> bool:
    return challenger > baseline and challenger >= baseline * (1 + margin)


def _percent(fraction: float, *, signed: bool = False) -> str:
    """A fraction as a whole percentage, rounded as the web page's Intl.NumberFormat rounds.

    Intl rounds the shortest decimal form of the number (``repr``), half away from zero.
    """
    whole = int((abs(Decimal(repr(fraction))) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    sign = ("-" if fraction < 0 and whole else "+") if signed else ""
    return f"{sign}{whole}%"


def _verdict(baseline: float, challenger: float, margin: float) -> str:
    """Both the gain and the required margin are relative to the rule's precision."""
    gain = _percent(_relative_gain(baseline, challenger), signed=True)
    numbers = f"Model precision {challenger:.2f} vs rule {baseline:.2f} ({gain})"
    if _beats(baseline, challenger, margin):
        return f"{numbers}; it clears the required {_percent(margin)} margin, so the model is used."
    return (
        f"{numbers}; it does not clear the required {_percent(margin)} margin, "
        "so the simpler rule is used."
    )


def _relative_gain(baseline: float, challenger: float) -> float:
    return (challenger - baseline) / baseline if baseline else 0.0


def _evidence(
    comparison: ModelComparison, eval_labels: BoolArray, trained_on: int, params: ProfileParams
) -> EvidenceDraft:
    suppressed = comparison.evaluated_customers < params.min_cell
    values: dict[str, float | int | str] = (
        {}
        if suppressed
        else {
            "method": comparison.method.value,
            "k": comparison.k,
            "evaluated_customers": comparison.evaluated_customers,
            "high_value_customers": int(eval_labels.sum()),
            "trained_on_customers": trained_on,
            "baseline_precision_at_k": comparison.baseline_precision_at_k,
            "challenger_precision_at_k": comparison.challenger_precision_at_k,
            "relative_gain": _relative_gain(
                comparison.baseline_precision_at_k, comparison.challenger_precision_at_k
            ),
            "margin_required": comparison.margin_required,
        }
    )
    if not suppressed and comparison.challenger_brier is not None:
        values["challenger_brier"] = comparison.challenger_brier
    label = (
        f"Promising-customer scorers compared on customers with at most "
        f"{params.promising_tenure_days} days of history: model vs rule, precision at k"
    )
    return EvidenceDraft(
        COMPARISON_KEY,
        EvidenceKind.MODEL_COMPARISON,
        label,
        values,
        n=None if suppressed else comparison.evaluated_customers,
        suppressed=suppressed,
    )
