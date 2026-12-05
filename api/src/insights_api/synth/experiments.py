"""Experiment files: synthetic CSVs whose outcome is known before they are uploaded.

Every file is derived deterministically from the repository's own generator,
so ``samples/`` can be rebuilt byte for byte and the API serves exactly the
same bytes (``GET /samples/{name}.csv``)::

    python -m insights_api.synth.experiments ../samples

* ``clean-sample``: 40 Orchard customers; the privacy gate accepts it.
* ``contains-identifiers``: 40 Harbor customers plus a fake e-mail column; rejected.
* ``planted-trait``: the full Orchard demo history in which the trait
  "Placed most orders through the kiosk channel" is deliberately made
  :data:`PLANTED_FACTOR` times as common among the most valuable customers as
  among everyone. The profile should find it with that lift.
* ``shuffled-history``: the full Orchard demo history with each customer's
  purchases *after* the holdout cutoff handed to another customer at random.
  What a customer did before the cutoff then says nothing about what "they"
  did after it, so the holdout test should fail.

The planting and the shuffle use the profile's default windows
(:class:`~insights_api.contracts.ProfileParams`) only to know where the cutoff
falls and who counts as valuable; they never change an analytics threshold.
"""

from __future__ import annotations

import argparse
import math
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path

import numpy as np

from insights_api.contracts import ProfileParams, TransactionRow
from insights_api.synth.csv_io import csv_with_identifiers, sample_rows, to_csv
from insights_api.synth.generator import generate_transactions

PLANTED_TENANT = "orchard"
PLANTED_CHANNEL = "kiosk"  # a channel the demo data never uses, so only planted customers have it
PLANTED_TRAIT_KEY = f"channel_majority:{PLANTED_CHANNEL}"
PLANTED_TRAIT_LABEL = f"Placed most orders through the {PLANTED_CHANNEL} channel"
PLANTED_FACTOR = 3.0  # share among valuable customers / share among everyone
PLANTED_SHARE_VALUABLE = 0.45  # share of the valuable customers given the trait
PLANTED_SEED = 101

SHUFFLED_TENANT = "orchard"
SHUFFLED_SEED = 202

_PARAMS = ProfileParams()  # the defaults a profile is built with


@dataclass(frozen=True, slots=True)
class SampleFile:
    name: str
    title: str
    description: str
    expected: str
    render: Callable[[], bytes]


def holdout_cutoff(rows: Sequence[TransactionRow], params: ProfileParams = _PARAMS) -> datetime:
    """The cutoff a profile uses: ``holdout_days`` before the midnight after the last purchase."""
    last = max(row.occurred_at for row in rows)
    end = last.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    return end - timedelta(days=params.holdout_days)


def valuable_before(
    rows: Sequence[TransactionRow], cutoff: datetime, params: ProfileParams = _PARAMS
) -> tuple[list[str], list[str]]:
    """(valuable, everyone else) among customers who bought before ``cutoff``.

    Valuable means the top share by spend before the cutoff, ties going to the
    lower customer reference: the same rule the profile applies.
    """
    spend: dict[str, int] = {}
    for row in rows:
        if row.occurred_at < cutoff:
            spend[row.customer_ref] = spend.get(row.customer_ref, 0) + row.amount_cents
    known = sorted(spend)
    count = max(1, math.ceil((1 - params.valuable_quantile) * len(known)))
    ranked = sorted(known, key=lambda ref: -spend[ref])  # stable: ties keep reference order
    valuable = set(ranked[:count])
    return sorted(valuable), [ref for ref in known if ref not in valuable]


def planted_trait_rows() -> list[TransactionRow]:
    """Orchard's history with the kiosk-channel trait planted at :data:`PLANTED_FACTOR`.

    A planted customer has every purchase moved to the kiosk channel, so the
    trait holds for them at the cutoff. Exactly ``PLANTED_SHARE_VALUABLE`` of
    the valuable customers and ``PLANTED_SHARE_VALUABLE / PLANTED_FACTOR`` of
    everyone get it, so its lift is the planted factor up to rounding.
    """
    rows = generate_transactions(PLANTED_TENANT)
    valuable, others = valuable_before(rows, holdout_cutoff(rows))
    from_valuable = round(PLANTED_SHARE_VALUABLE * len(valuable))
    overall = round(PLANTED_SHARE_VALUABLE / PLANTED_FACTOR * (len(valuable) + len(others)))
    rng = np.random.default_rng(PLANTED_SEED)
    planted = {str(ref) for ref in rng.choice(valuable, from_valuable, replace=False)}
    planted |= {str(ref) for ref in rng.choice(others, overall - from_valuable, replace=False)}
    return [
        replace(row, channel=PLANTED_CHANNEL) if row.customer_ref in planted else row
        for row in rows
    ]


def shuffled_history_rows() -> list[TransactionRow]:
    """Orchard's history with every customer's post-cutoff purchases given to another customer.

    Purchases before the cutoff are untouched, so the profile itself is the
    same as Orchard's; the purchases after it follow a random permutation of
    customers, which breaks the link between before and after.
    """
    rows = generate_transactions(SHUFFLED_TENANT)
    cutoff = holdout_cutoff(rows)
    refs = sorted({row.customer_ref for row in rows})
    permutation = np.random.default_rng(SHUFFLED_SEED).permutation(len(refs))
    new_owner = {ref: refs[int(target)] for ref, target in zip(refs, permutation, strict=True)}
    shuffled = [
        row if row.occurred_at < cutoff else replace(row, customer_ref=new_owner[row.customer_ref])
        for row in rows
    ]
    shuffled.sort(key=lambda row: (row.occurred_at, row.customer_ref))
    return shuffled


SAMPLES: tuple[SampleFile, ...] = (
    SampleFile(
        name="clean-sample",
        title="Clean sample",
        description="Purchase history of 40 synthetic Orchard Demo Retail customers, with only "
        "the five allowed columns.",
        expected="Accepted by the privacy gate. With only 40 customers every trait group is "
        "under the 10-customer minimum, so a profile built from it withholds its traits and "
        "fails its holdout test.",
        render=lambda: to_csv(sample_rows("orchard", customers=40)),
    ),
    SampleFile(
        name="contains-identifiers",
        title="Contains identifiers",
        description="40 synthetic Harbor Demo Travel customers with an extra email column of "
        "fake @demo.example addresses.",
        expected="Rejected by the privacy gate (identifier column and e-mail values). No rows "
        "are stored and no profile can be built.",
        render=lambda: csv_with_identifiers("harbor"),
    ),
    SampleFile(
        name="planted-trait",
        title="Planted trait",
        description=f"A copy of the Orchard demo history in which the trait "
        f"“{PLANTED_TRAIT_LABEL}” was deliberately made {PLANTED_FACTOR:g} times as common "
        f"among the most valuable customers as among everyone.",
        expected=f"Accepted. The profile lists “{PLANTED_TRAIT_LABEL}” with a lift close to "
        f"{PLANTED_FACTOR:g}.",
        render=lambda: to_csv(planted_trait_rows()),
    ),
    SampleFile(
        name="shuffled-history",
        title="Shuffled history",
        description="A copy of the Orchard demo history in which each customer's purchases "
        "after the holdout cutoff were handed to another customer at random, breaking the "
        "link between what a customer did before the cutoff and after it.",
        expected="Accepted, and a profile can be built, but it fails its holdout test and "
        "cannot be published.",
        render=lambda: to_csv(shuffled_history_rows()),
    ),
)

SAMPLE_NAMES: tuple[str, ...] = tuple(sample.name for sample in SAMPLES)


def get_sample(name: str) -> SampleFile:
    for sample in SAMPLES:
        if sample.name == name:
            return sample
    raise KeyError(name)


@cache
def sample_csv(name: str) -> bytes:
    """The bytes of one sample file; the same bytes that are committed in ``samples/``."""
    return get_sample(name).render()


def write_samples(directory: Path) -> list[Path]:
    """Write every sample as ``<name>.csv`` into ``directory``."""
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for sample in SAMPLES:
        path = directory / f"{sample.name}.csv"
        path.write_bytes(sample_csv(sample.name))
        written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m insights_api.synth.experiments",
        description="Write the sample and experiment CSV files.",
    )
    parser.add_argument("directory", type=Path, help="where to write them (the repo's samples/)")
    for path in write_samples(parser.parse_args(argv).directory):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
