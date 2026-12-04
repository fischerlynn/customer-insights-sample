"""Seeded generator of pseudonymized purchase history.

Every timestamp is placed relative to :data:`DATA_END`, a fixed constant, so
the same seed always yields the same rows and nothing depends on today's date.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import numpy as np

from insights_api.contracts import TransactionRow
from insights_api.synth.tenants import TENANTS, Segment, Tenant

DATA_END = datetime(2026, 6, 30, tzinfo=UTC)
DATA_START = datetime(2024, 1, 1, tzinfo=UTC)
SPAN_DAYS = (DATA_END - DATA_START).days  # about 30 months


def generate_transactions(tenant: str, *, seed: int | None = None) -> list[TransactionRow]:
    """Purchase history for ``"orchard"`` or ``"harbor"``, sorted by time.

    ``seed=None`` uses the tenant's fixed default seed, so the demo data is
    identical on every machine.
    """
    try:
        recipe = TENANTS[tenant]
    except KeyError:
        raise ValueError(f"unknown tenant {tenant!r}; expected one of {sorted(TENANTS)}") from None
    rng = np.random.default_rng(recipe.default_seed if seed is None else seed)
    refs = _customer_refs(rng, recipe.customers)
    rows: list[TransactionRow] = []
    for ref in refs:
        rows.extend(_customer_history(rng, recipe, ref))
    rows.sort(key=lambda row: (row.occurred_at, row.customer_ref))
    return rows


def _customer_refs(rng: np.random.Generator, count: int) -> list[str]:
    refs: list[str] = []
    seen: set[str] = set()
    while len(refs) < count:
        ref = f"c_{int(rng.integers(0, 16**10)):010x}"
        if ref not in seen:
            seen.add(ref)
            refs.append(ref)
    return refs


def _acquisition_day(rng: np.random.Generator) -> float:
    """Sign-ups grow linearly over the period (density from 0.5 to 1.5), like a growing business.

    Inverse CDF of that density, so recent cohorts are larger than early ones.
    """
    u = float(rng.random())
    return SPAN_DAYS * (math.sqrt(1 + 8 * u) - 1) / 2


def _customer_history(rng: np.random.Generator, tenant: Tenant, ref: str) -> list[TransactionRow]:
    shares = np.array([segment.share for segment in tenant.segments])
    segment = tenant.segments[int(rng.choice(len(shares), p=shares / shares.sum()))]
    start = _acquisition_day(rng)
    stop = min(
        start + segment.early_window_days + float(rng.exponential(segment.lifetime_days)), SPAN_DAYS
    )

    counts, weights = zip(*segment.early_orders, strict=True)
    early_count = int(rng.choice(counts, p=np.array(weights) / sum(weights)))
    window = segment.early_window_days
    days = [start, *sorted(start + float(rng.uniform(0, window)) for _ in range(early_count - 1))]
    day = start + window
    while True:
        day += float(rng.exponential(1 / segment.rate_per_day))
        if day >= stop:
            break
        days.append(day)

    home = str(rng.choice(tenant.categories))
    rows = []
    for position, when in enumerate(day for day in days if day < SPAN_DAYS):
        factor = segment.first_basket_factor if position == 0 else 1.0
        rows.append(
            TransactionRow(
                customer_ref=ref,
                occurred_at=_timestamp(when),
                amount_cents=_basket_cents(rng, segment, factor),
                category=home
                if rng.random() < segment.category_loyalty
                else str(rng.choice(tenant.categories)),
                channel=str(rng.choice(tenant.channels, p=np.array(segment.channel_weights))),
            )
        )
    return rows


def _basket_cents(rng: np.random.Generator, segment: Segment, factor: float) -> int:
    mu = math.log(segment.basket_mean * factor) - segment.basket_sigma**2 / 2
    return max(100, round(float(rng.lognormal(mu, segment.basket_sigma)) * 100))


def _timestamp(day: float) -> datetime:
    return DATA_START + timedelta(seconds=round(day * 86_400))
