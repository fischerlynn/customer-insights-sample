"""Recalculates a profile's results from an exported dataset CSV, from the written specification only.

Standard library only. Every share, lift and rate is an exact fraction; rounding happens only when a value is
compared with what was displayed.
"""

from __future__ import annotations

import csv
import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path

HOLDOUT_DAYS = 180
TOP_SHARE = Fraction(1, 10)
MIN_GROUP = 10
EARLY_DAYS = 30
RECENT_DAYS = 60
TENURE_DAYS = 365
CHANNEL_TRAITS = 6
HOLDOUT_TRAITS = 3
HOLDOUT_MIN_MATCHES = 2
OUTCOME_PERCENTILE = Fraction(90)
PASS_MIN_MATCHED = 10
PASS_LIFT = Fraction(3, 2)
CHANNEL_PREFIX = "channel_majority:"


@dataclass(frozen=True, slots=True)
class Purchase:
    customer: str
    at: datetime
    cents: int
    category: str
    channel: str


@dataclass(frozen=True, slots=True)
class TraitSpec:
    key: str
    label: str
    threshold: Fraction


@dataclass(frozen=True, slots=True)
class TraitResult:
    key: str
    label: str
    threshold: Fraction
    n_valuable: int
    n_all: int
    valuable: int
    total: int
    holders: frozenset[str]

    @property
    def suppressed(self) -> bool:
        return self.n_valuable < MIN_GROUP or self.n_all < MIN_GROUP

    @property
    def share_valuable(self) -> Fraction:
        return Fraction(self.n_valuable, self.valuable)

    @property
    def share_all(self) -> Fraction:
        return Fraction(self.n_all, self.total)

    @property
    def lift(self) -> Fraction | None:
        return self.share_valuable / self.share_all if self.n_all else None


@dataclass(frozen=True, slots=True)
class HoldoutResult:
    traits: tuple[str, ...]
    matched: int
    high_value_matched: int
    high_value_all: int
    evaluated: int
    p90_cents: Fraction

    @property
    def rate_matched(self) -> Fraction:
        return Fraction(self.high_value_matched, self.matched) if self.matched else Fraction(0)

    @property
    def rate_all(self) -> Fraction:
        return Fraction(self.high_value_all, self.evaluated) if self.evaluated else Fraction(0)

    @property
    def lift(self) -> Fraction:
        return self.rate_matched / self.rate_all if self.rate_all else Fraction(0)

    @property
    def passed(self) -> bool:
        return self.matched >= PASS_MIN_MATCHED and self.lift >= PASS_LIFT


@dataclass(frozen=True, slots=True)
class Result:
    first_purchase: datetime
    cutoff: datetime
    data_end: datetime
    total: int
    valuable: frozenset[str]
    spend_share: Fraction
    traits: tuple[TraitResult, ...]
    holdout: HoldoutResult
    traits_by_label: dict[str, TraitResult] = field(default_factory=dict)


def parse_amount(text: str) -> int:
    try:
        value = Decimal(text.strip())
    except InvalidOperation as error:
        raise ValueError(f"not an amount: {text!r}") from error
    cents = value * 100
    if cents != cents.to_integral_value():
        raise ValueError(f"amount has more than two decimals: {text!r}")
    return int(cents)


def parse_time(text: str) -> datetime:
    parsed = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def read_csv(path: Path) -> list[Purchase]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [
            Purchase(
                customer=row["customer_ref"],
                at=parse_time(row["occurred_at"]),
                cents=parse_amount(row["amount"]),
                category=row["category"],
                channel=row["channel"],
            )
            for row in csv.DictReader(handle)
        ]


def first_midnight_after(moment: datetime) -> datetime:
    day = moment.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return day + timedelta(days=1)


def top_count(population: int) -> int:
    return max(1, math.ceil(TOP_SHARE * population))


def median(values: list[Fraction]) -> Fraction:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def percentile(values: list[int], q: Fraction) -> Fraction:
    """The q-th percentile with linear interpolation between the closest ranks."""
    ordered = sorted(values)
    position = (len(ordered) - 1) * q / 100
    lower = math.floor(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (position - lower) * (ordered[upper] - ordered[lower])


def channel_label(channel: str) -> str:
    return f"Placed most orders through the {channel} channel"


FIXED_TRAITS = (
    TraitSpec("multi_category", "Bought in 3 or more categories", Fraction(3)),
    TraitSpec("early_repeat", "Bought 2 or more times in their first 30 days", Fraction(2)),
    TraitSpec("early_breadth", "Bought in 2 or more categories in their first 30 days", Fraction(2)),
    TraitSpec("frequent", "Placed 6 or more orders", Fraction(6)),
    TraitSpec("recent", "Bought in the last 60 days", Fraction(RECENT_DAYS)),
    TraitSpec("tenured", "First bought at least 365 days ago", Fraction(TENURE_DAYS)),
    TraitSpec("high_aov", "Average order above the median of all customers", Fraction(0)),
    TraitSpec("multi_channel", "Bought through 2 or more channels", Fraction(2)),
)


def recalculate(purchases: list[Purchase]) -> Result:
    if not purchases:
        raise ValueError("the export has no purchases")
    data_end = first_midnight_after(max(p.at for p in purchases))
    cutoff = data_end - timedelta(days=HOLDOUT_DAYS)
    before: dict[str, list[Purchase]] = {}
    after: dict[str, int] = {}
    for purchase in purchases:
        if purchase.at < cutoff:
            before.setdefault(purchase.customer, []).append(purchase)
        else:
            after[purchase.customer] = after.get(purchase.customer, 0) + purchase.cents
    if not before:
        raise ValueError("no purchase falls before the cutoff")
    population = sorted(before)
    spend = {ref: sum(p.cents for p in before[ref]) for ref in population}
    ranked = sorted(population, key=lambda ref: (-spend[ref], ref))
    valuable = frozenset(ranked[: top_count(len(population))])
    total_spend = sum(spend.values())
    spend_share = Fraction(sum(spend[ref] for ref in valuable), total_spend) if total_spend else Fraction(0)

    average = {ref: Fraction(spend[ref], len(before[ref])) for ref in population}
    median_average = median(list(average.values()))

    channel_weight: dict[str, Fraction] = {}
    for ref in population:
        orders = before[ref]
        for channel, count in Counter(p.channel for p in orders).items():
            channel_weight[channel] = channel_weight.get(channel, Fraction(0)) + Fraction(count, len(orders))
    channels = sorted(channel_weight, key=lambda c: (-channel_weight[c], c))[:CHANNEL_TRAITS]

    holders: dict[str, set[str]] = {spec.key: set() for spec in FIXED_TRAITS}
    for channel in channels:
        holders[CHANNEL_PREFIX + channel] = set()
    recent_from = cutoff - timedelta(days=RECENT_DAYS)
    tenured_by = cutoff - timedelta(days=TENURE_DAYS)
    for ref in population:
        orders = before[ref]
        first = min(p.at for p in orders)
        last = max(p.at for p in orders)
        early = [p for p in orders if p.at < first + timedelta(days=EARLY_DAYS)]
        held = {
            "multi_category": len({p.category for p in orders}) >= 3,
            "early_repeat": len(early) >= 2,
            "early_breadth": len({p.category for p in early}) >= 2,
            "frequent": len(orders) >= 6,
            "recent": last >= recent_from,
            "tenured": first <= tenured_by,
            "high_aov": average[ref] > median_average,
            "multi_channel": len({p.channel for p in orders}) >= 2,
        }
        counts = Counter(p.channel for p in orders)
        for channel in channels:
            held[CHANNEL_PREFIX + channel] = Fraction(counts[channel], len(orders)) > Fraction(1, 2)
        for key, has in held.items():
            if has:
                holders[key].add(ref)

    specs = list(FIXED_TRAITS)
    # The average-order threshold is the median itself, in cents.
    specs[6] = TraitSpec("high_aov", specs[6].label, median_average)
    specs += [TraitSpec(CHANNEL_PREFIX + c, channel_label(c), Fraction(1, 2)) for c in channels]
    results = [
        TraitResult(
            key=spec.key,
            label=spec.label,
            threshold=spec.threshold,
            n_valuable=len(holders[spec.key] & valuable),
            n_all=len(holders[spec.key]),
            valuable=len(valuable),
            total=len(population),
            holders=frozenset(holders[spec.key]),
        )
        for spec in specs
    ]
    shown = sorted((t for t in results if not t.suppressed), key=lambda t: (-(t.lift or 0), t.key))
    hidden = sorted((t for t in results if t.suppressed), key=lambda t: t.key)
    ordered = tuple(shown + hidden)

    chosen = [t for t in shown if (t.lift or 0) > 1][:HOLDOUT_TRAITS]
    matched = {
        ref for ref in population if sum(ref in t.holders for t in chosen) >= HOLDOUT_MIN_MATCHES
    }
    later = [after.get(ref, 0) for ref in population]
    p90 = percentile(later, OUTCOME_PERCENTILE)
    high = {ref for ref in population if after.get(ref, 0) > 0 and after.get(ref, 0) >= p90}
    holdout = HoldoutResult(
        traits=tuple(t.key for t in chosen),
        matched=len(matched),
        high_value_matched=len(matched & high),
        high_value_all=len(high),
        evaluated=len(population),
        p90_cents=p90,
    )
    return Result(
        first_purchase=min(p.at for p in purchases),
        cutoff=cutoff,
        data_end=data_end,
        total=len(population),
        valuable=valuable,
        spend_share=spend_share,
        traits=ordered,
        holdout=holdout,
        traits_by_label={t.label: t for t in ordered},
    )
