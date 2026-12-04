"""Ranking helpers shared by the valuable cohort, the holdout and the promising scorer.

Ties are always broken by customer index (and the index follows the sorted
customer reference), so the same input gives the same ranking on every run.
"""

from __future__ import annotations

import math

import numpy as np

from insights_api.analytics.frame import BoolArray, FloatArray, IntArray


def top_k(scores: FloatArray, k: int) -> IntArray:
    """Positions of the ``k`` highest scores; ties go to the lower position."""
    order = np.argsort(-scores, kind="stable")
    return np.asarray(order[:k], dtype=np.int64)


def top_fraction_mask(scores: FloatArray, fraction: float) -> BoolArray:
    """Boolean mask of the top ``fraction`` of ``scores`` (at least one when non-empty)."""
    mask = np.zeros(len(scores), dtype=bool)
    if len(scores):
        mask[top_k(scores, max(1, math.ceil(fraction * len(scores))))] = True
    return mask


def percentile_ranks(values: FloatArray) -> FloatArray:
    """Mid-rank percentiles in (0, 1]; tied values share the same rank."""
    if len(values) == 0:
        return np.zeros(0)
    _, inverse, counts = np.unique(values, return_inverse=True, return_counts=True)
    mid = np.cumsum(counts) - (counts - 1) / 2
    return np.asarray(mid[inverse] / len(values), dtype=np.float64)


def precision_at_k(scores: FloatArray, labels: BoolArray, k: int) -> float:
    if k <= 0 or len(scores) == 0:
        return 0.0
    picked = top_k(scores, k)
    return float(labels[picked].mean())


def high_value_outcome(spend: FloatArray, quantile: float) -> BoolArray:
    """Customers whose spend reaches the ``quantile`` of the group, and is above zero.

    The zero guard matters on sparse windows where most customers bought
    nothing: otherwise "top 10%" could include people who spent nothing.
    """
    if len(spend) == 0:
        return np.zeros(0, dtype=bool)
    threshold = float(np.quantile(spend, quantile))
    return np.asarray((spend >= threshold) & (spend > 0), dtype=bool)
