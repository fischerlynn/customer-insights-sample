"""Columnar view of the transactions, built once per profile.

Everything downstream is vectorised numpy over these arrays, which is what
keeps a 30,000-row profile in well under a second of feature work.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np
import numpy.typing as npt

from insights_api.contracts import TransactionRow

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]
BoolArray = npt.NDArray[np.bool_]

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class Frame:
    refs: tuple[str, ...]  # sorted, so customer index order is deterministic
    customer: IntArray  # per row: index into refs
    day: FloatArray  # per row: days since the Unix epoch
    amount: FloatArray  # per row: cents
    category: IntArray  # per row: index into categories
    channel: IntArray  # per row: index into channels
    categories: tuple[str, ...]
    channels: tuple[str, ...]

    @property
    def n_customers(self) -> int:
        return len(self.refs)


def build_frame(rows: Sequence[TransactionRow]) -> Frame:
    if not rows:
        raise ValueError("cannot build a profile from zero transactions")
    refs, customer = np.unique([row.customer_ref for row in rows], return_inverse=True)
    categories, category = np.unique([row.category for row in rows], return_inverse=True)
    channels, channel = np.unique([row.channel for row in rows], return_inverse=True)
    day = np.array(
        [(row.occurred_at - EPOCH).total_seconds() / 86_400 for row in rows], dtype=np.float64
    )
    return Frame(
        refs=tuple(str(ref) for ref in refs),
        customer=customer.astype(np.int64),
        day=day,
        amount=np.array([row.amount_cents for row in rows], dtype=np.float64),
        category=category.astype(np.int64),
        channel=channel.astype(np.int64),
        categories=tuple(str(c) for c in categories),
        channels=tuple(str(c) for c in channels),
    )


def to_day(moment: datetime) -> float:
    return (moment - EPOCH).total_seconds() / 86_400
