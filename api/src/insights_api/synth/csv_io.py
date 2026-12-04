"""CSV rendering of synthetic rows, in exactly the format the privacy gate accepts."""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence

from insights_api.contracts import REQUIRED_COLUMNS, TransactionRow
from insights_api.synth.generator import generate_transactions


def _amount(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}{abs(cents) // 100}.{abs(cents) % 100:02d}"


def _cells(row: TransactionRow) -> list[str]:
    return [
        row.customer_ref,
        row.occurred_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        _amount(row.amount_cents),
        row.category,
        row.channel,
    ]


def to_csv(rows: Sequence[TransactionRow]) -> bytes:
    """UTF-8 CSV with the required header, LF line endings, UTC ``Z`` timestamps."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(REQUIRED_COLUMNS)
    writer.writerows(_cells(row) for row in rows)
    return buffer.getvalue().encode("utf-8")


def sample_rows(tenant: str, *, customers: int) -> list[TransactionRow]:
    """All rows of the first ``customers`` customers (by reference), for small demo files."""
    rows = generate_transactions(tenant)
    keep = set(sorted({row.customer_ref for row in rows})[:customers])
    return [row for row in rows if row.customer_ref in keep]


def csv_with_identifiers(tenant: str = "harbor") -> bytes:
    """A small file with an extra ``email`` column of obviously fake addresses.

    It exists to show the privacy gate rejecting a file: both the column name
    and its values must trip the gate.
    """
    rows = sample_rows(tenant, customers=40)
    numbers = {
        ref: index for index, ref in enumerate(sorted({row.customer_ref for row in rows}), 1)
    }
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow([*REQUIRED_COLUMNS, "email"])
    for row in rows:
        writer.writerow([*_cells(row), f"customer{numbers[row.customer_ref]:03d}@demo.example"])
    return buffer.getvalue().encode("utf-8")
