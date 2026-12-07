"""Recalculates the model-versus-rule comparison from an exported dataset CSV.

Standard library only: its own logistic regression (Newton's method, run to convergence), so it shares neither code
nor a solver with the product. The method, as documented:

- Two snapshots: the profile cutoff (evaluation) and 180 days earlier (training). "Recent" customers are those whose
  first purchase was at most 120 days before the snapshot.
- A customer is high value if their spend in the 180 days after the snapshot is above zero and reaches the 90th
  percentile of everyone who had bought by then.
- The rule averages three mid-rank percentiles among recent customers: recency, number of orders, spend.
- The model is a logistic regression (L2, C = 1, intercept not penalised) on standardised inputs, fitted on the
  training snapshot only.
- Both are scored by precision among their top k = ceil(10% of recent customers). The model is used only if it is
  better by at least 10% of the rule's precision.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import datetime, timedelta
from fractions import Fraction

from recalc import HOLDOUT_DAYS, OUTCOME_PERCENTILE, Purchase, percentile

RECENT_TENURE = timedelta(days=120)
WINDOW = timedelta(days=HOLDOUT_DAYS)
EARLY = timedelta(days=30)
TOP_FRACTION = Fraction(1, 10)
MARGIN = Fraction(1, 10)
MIN_EVALUATED = 10
MIN_POSITIVES = 5
DAY = timedelta(days=1)


@dataclass(frozen=True, slots=True)
class Comparison:
    k: int
    evaluated: int
    high_value: int
    trained_on: int
    rule_hits: int
    model_hits: int | None  # None when no model could be fitted
    brier: float | None

    @property
    def rule_precision(self) -> Fraction:
        return Fraction(self.rule_hits, self.k)

    @property
    def model_precision(self) -> Fraction:
        return Fraction(self.model_hits or 0, self.k)

    @property
    def gain(self) -> Fraction:
        return (self.model_precision - self.rule_precision) / self.rule_precision if self.rule_hits else Fraction(0)

    @property
    def learned(self) -> bool:
        better = self.model_precision > self.rule_precision
        return self.model_hits is not None and better and self.model_precision >= self.rule_precision * (1 + MARGIN)


@dataclass(frozen=True, slots=True)
class Past:
    """One customer's purchases before a snapshot."""

    orders: int
    cents: int
    first: datetime
    last: datetime
    categories: int
    channels: dict[str, int]
    early_orders: int
    early_categories: int
    early_cents: int


def past_at(purchases: list[Purchase], moment: datetime) -> dict[str, Past]:
    """Everyone who had bought before `moment`, in customer order (ties in a ranking go to the earlier one)."""
    grouped: dict[str, list[Purchase]] = {}
    for p in purchases:
        if p.at < moment:
            grouped.setdefault(p.customer, []).append(p)
    found: dict[str, Past] = {}
    for ref in sorted(grouped):
        mine = grouped[ref]
        first = min(p.at for p in mine)
        early = [p for p in mine if p.at < first + EARLY]
        channels: dict[str, int] = {}
        for p in mine:
            channels[p.channel] = channels.get(p.channel, 0) + 1
        found[ref] = Past(
            orders=len(mine),
            cents=sum(p.cents for p in mine),
            first=first,
            last=max(p.at for p in mine),
            categories=len({p.category for p in mine}),
            channels=channels,
            early_orders=len(early),
            early_categories=len({p.category for p in early}),
            early_cents=sum(p.cents for p in early),
        )
    return found


def high_value(purchases: list[Purchase], known: dict[str, Past], moment: datetime) -> set[str]:
    later = dict.fromkeys(known, 0)
    for p in purchases:
        if p.customer in later and moment <= p.at < moment + WINDOW:
            later[p.customer] += p.cents
    bar = percentile(list(later.values()), OUTCOME_PERCENTILE)
    return {ref for ref, cents in later.items() if cents > 0 and cents >= bar}


def recent(known: dict[str, Past], moment: datetime) -> list[str]:
    return [ref for ref, past in known.items() if moment - past.first <= RECENT_TENURE]


def mid_ranks(values: list[int]) -> list[Fraction]:
    """1-based ranks, ties sharing the average of the ranks they cover."""
    ordered = sorted(values)
    return [Fraction(bisect_left(ordered, v) + 1 + bisect_right(ordered, v), 2) for v in values]


def rule_scores(known: dict[str, Past], refs: list[str]) -> list[Fraction]:
    start = min(known[ref].last for ref in refs)
    latest = mid_ranks([(known[ref].last - start) // timedelta(microseconds=1) for ref in refs])
    orders = mid_ranks([known[ref].orders for ref in refs])
    spend = mid_ranks([known[ref].cents for ref in refs])
    return [a + b + c for a, b, c in zip(latest, orders, spend, strict=True)]


def hits_at_k(scores: list[Fraction] | list[float], labels: list[bool], k: int) -> int:
    order = sorted(range(len(scores)), key=lambda i: (-scores[i], i))
    return sum(labels[i] for i in order[:k])


def model_inputs(past: Past, moment: datetime, channels: list[str]) -> list[float]:
    dollars = past.cents / 100
    return [
        math.log1p(past.orders),
        math.log1p(dollars),
        math.log1p(dollars / past.orders),
        (moment - past.last) / DAY,
        (moment - past.first) / DAY,
        float(past.categories),
        float(len(past.channels)),
        math.log1p(past.early_orders),
        float(past.early_categories),
        math.log1p(past.early_cents / 100),
        *(past.channels.get(channel, 0) / past.orders for channel in channels),
    ]


def standardise(rows: list[list[float]]) -> tuple[list[float], list[float]]:
    count = len(rows)
    means = [math.fsum(column) / count for column in zip(*rows, strict=True)]
    spreads = [
        math.sqrt(math.fsum((x - mean) ** 2 for x in column) / count)
        for column, mean in zip(zip(*rows, strict=True), means, strict=True)
    ]
    # A column that never varies carries no information.
    return means, [spread if spread > 1e-12 else 1.0 for spread in spreads]


def scaled(row: list[float], means: list[float], spreads: list[float]) -> list[float]:
    """The standardised row with a trailing 1 for the intercept."""
    return [(x - m) / s for x, m, s in zip(row, means, spreads, strict=True)] + [1.0]


def sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-z)) if z >= 0 else math.exp(z) / (1 + math.exp(z))


def solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting."""
    size = len(vector)
    a = [[*row, value] for row, value in zip(matrix, vector, strict=True)]
    for i in range(size):
        pivot = max(range(i, size), key=lambda r: abs(a[r][i]))
        a[i], a[pivot] = a[pivot], a[i]
        for r in range(i + 1, size):
            factor = a[r][i] / a[i][i]
            for c in range(i, size + 1):
                a[r][c] -= factor * a[i][c]
    x = [0.0] * size
    for i in reversed(range(size)):
        x[i] = (a[i][size] - sum(a[i][c] * x[c] for c in range(i + 1, size))) / a[i][i]
    return x


def fit(rows: list[list[float]], labels: list[bool]) -> list[float]:
    """Weights minimising log loss + half the squared weights, the intercept (last) not penalised."""

    def loss(weights: list[float]) -> float:
        total = 0.5 * math.fsum(w * w for w in weights[:-1])
        for row, label in zip(rows, labels, strict=True):
            z = sum(w * x for w, x in zip(weights, row, strict=True))
            total += max(z, 0) - z * label + math.log1p(math.exp(-abs(z)))
        return total

    width = len(rows[0])
    weights = [0.0] * width
    current = loss(weights)
    for _ in range(100):
        gradient = [*weights[:-1], 0.0]
        hessian = [[1.0 if i == j and i < width - 1 else 0.0 for j in range(width)] for i in range(width)]
        for row, label in zip(rows, labels, strict=True):
            p = sigmoid(sum(w * x for w, x in zip(weights, row, strict=True)))
            weight = p * (1 - p)
            for i, x in enumerate(row):
                gradient[i] += (p - label) * x
                for j, y in enumerate(row):
                    hessian[i][j] += weight * x * y
        if max(abs(g) for g in gradient) < 1e-9:
            return weights
        step = solve(hessian, gradient)
        scale = 1.0
        while True:
            trial = [w - scale * s for w, s in zip(weights, step, strict=True)]
            after = loss(trial)
            if after <= current or scale < 1e-6:
                break
            scale /= 2
        weights, current = trial, after
    raise ValueError("the logistic regression did not converge")


def compare(purchases: list[Purchase], cutoff: datetime) -> Comparison:
    earlier = cutoff - WINDOW
    known_then, known_now = past_at(purchases, earlier), past_at(purchases, cutoff)
    train, evaluate = recent(known_then, earlier), recent(known_now, cutoff)
    k = max(1, math.ceil(TOP_FRACTION * len(evaluate)))
    won_then = high_value(purchases, known_then, earlier) if known_then else set()
    won_now = high_value(purchases, known_now, cutoff)
    labels = [ref in won_now for ref in evaluate]
    train_labels = [ref in won_then for ref in train]
    rule_hits = hits_at_k(rule_scores(known_now, evaluate), labels, k) if evaluate else 0
    model_hits: int | None = None
    brier: float | None = None
    if len(evaluate) >= MIN_EVALUATED and MIN_POSITIVES <= sum(train_labels) < len(train):
        channels = sorted({p.channel for p in purchases})
        rows = [model_inputs(known_then[ref], earlier, channels) for ref in train]
        means, spreads = standardise(rows)
        weights = fit([scaled(row, means, spreads) for row in rows], train_labels)
        chances = [
            sigmoid(
                sum(
                    w * x
                    for w, x in zip(
                        weights, scaled(model_inputs(known_now[ref], cutoff, channels), means, spreads), strict=True
                    )
                )
            )
            for ref in evaluate
        ]
        model_hits = hits_at_k(chances, labels, k)
        brier = math.fsum((c - label) ** 2 for c, label in zip(chances, labels, strict=True)) / len(labels)
    return Comparison(k, len(evaluate), sum(labels), len(train), rule_hits, model_hits, brier)
