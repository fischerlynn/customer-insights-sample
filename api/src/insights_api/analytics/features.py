"""Per-customer features as of a snapshot date.

A snapshot only ever looks at transactions strictly before it, so a feature
computed at the cutoff cannot leak anything from the held-out window.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from insights_api.analytics.frame import BoolArray, FloatArray, Frame

EARLY_DAYS = 30  # "early life" = the first 30 days after a customer's first purchase


@dataclass(frozen=True, slots=True)
class Snapshot:
    at: float  # snapshot day (exclusive upper bound)
    known: BoolArray  # customer had at least one purchase before the snapshot
    orders: FloatArray
    spend: FloatArray  # cents
    avg_order: FloatArray
    tenure: FloatArray  # days since first purchase
    recency: FloatArray  # days since last purchase
    distinct_categories: FloatArray
    distinct_channels: FloatArray
    early_orders: FloatArray
    early_categories: FloatArray
    early_spend: FloatArray
    channel_share: FloatArray  # shape (customers, channels): share of orders per channel

    def readable(self, index: int) -> dict[str, float]:
        """The features shown on a customer page, rounded for display."""
        return {
            "orders": float(self.orders[index]),
            "total_spend_cents": float(self.spend[index]),
            "avg_order_cents": round(float(self.avg_order[index])),
            "distinct_categories": float(self.distinct_categories[index]),
            "distinct_channels": float(self.distinct_channels[index]),
            "tenure_days": round(float(self.tenure[index]), 1),
            "recency_days": round(float(self.recency[index]), 1),
            "early_orders": float(self.early_orders[index]),
            "early_categories": float(self.early_categories[index]),
        }


def _distinct_per_customer(
    frame: Frame, mask: BoolArray, codes: np.ndarray, width: int
) -> FloatArray:
    pairs = np.unique(frame.customer[mask] * width + codes[mask])
    return np.bincount(pairs // width, minlength=frame.n_customers).astype(np.float64)


def snapshot(frame: Frame, at: float) -> Snapshot:
    n = frame.n_customers
    before = frame.day < at
    cust = frame.customer[before]
    orders = np.bincount(cust, minlength=n).astype(np.float64)
    spend = np.bincount(cust, weights=frame.amount[before], minlength=n)
    known = orders > 0

    first = np.full(n, np.inf)
    np.minimum.at(first, cust, frame.day[before])
    last = np.full(n, -np.inf)
    np.maximum.at(last, cust, frame.day[before])

    early = before & (frame.day < first[frame.customer] + EARLY_DAYS)
    n_channels = len(frame.channels)
    channel_counts = np.bincount(
        cust * n_channels + frame.channel[before], minlength=n * n_channels
    ).reshape(n, n_channels)

    safe_orders = np.where(known, orders, 1.0)
    return Snapshot(
        at=at,
        known=known,
        orders=orders,
        spend=spend,
        avg_order=np.where(known, spend / safe_orders, 0.0),
        tenure=np.where(known, at - first, 0.0),
        recency=np.where(known, at - last, 0.0),
        distinct_categories=_distinct_per_customer(
            frame, before, frame.category, len(frame.categories)
        ),
        distinct_channels=_distinct_per_customer(frame, before, frame.channel, n_channels),
        early_orders=np.bincount(frame.customer[early], minlength=n).astype(np.float64),
        early_categories=_distinct_per_customer(
            frame, early, frame.category, len(frame.categories)
        ),
        early_spend=np.bincount(frame.customer[early], weights=frame.amount[early], minlength=n),
        channel_share=channel_counts / safe_orders[:, None],
    )


def window_spend(frame: Frame, start: float, end: float) -> FloatArray:
    """Total spend per customer in ``[start, end)``: the outcome being predicted."""
    inside = (frame.day >= start) & (frame.day < end)
    return np.bincount(
        frame.customer[inside], weights=frame.amount[inside], minlength=frame.n_customers
    )


def model_matrix(snap: Snapshot, rows: np.ndarray) -> FloatArray:
    """Inputs for the learned scorer. Money and counts are log-scaled: they are heavy-tailed."""
    columns = [
        np.log1p(snap.orders),
        np.log1p(snap.spend / 100),
        np.log1p(snap.avg_order / 100),
        snap.recency,
        snap.tenure,
        snap.distinct_categories,
        snap.distinct_channels,
        np.log1p(snap.early_orders),
        snap.early_categories,
        np.log1p(snap.early_spend / 100),
    ]
    stacked = np.column_stack([*columns, snap.channel_share])
    return np.asarray(stacked[rows], dtype=np.float64)
