"""Strict parsers for the two typed columns.

Strict on purpose: guessing day/month order or locale decimal separators would
silently corrupt the analysis, so anything ambiguous is rejected instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime

_AMOUNT = re.compile(r"^-?\d{1,12}(\.\d{1,2})?$")
_ISO_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_DATETIME = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:?\d{2})?$"
)


@dataclass(frozen=True, slots=True)
class ParsedTimestamp:
    value: datetime  # timezone-aware, UTC
    had_offset: bool  # False when the source gave no zone and UTC was assumed


def parse_timestamp(text: str) -> ParsedTimestamp | None:
    """Parse an extended-format ISO 8601 date or date-time and convert it to UTC.

    A date without a time means midnight UTC. A date-time without an offset is
    taken as UTC and flagged so the gate can warn about it.
    """
    raw = text.strip()
    if _ISO_DATE_ONLY.match(raw):
        try:
            day = date.fromisoformat(raw)
        except ValueError:
            return None
        return ParsedTimestamp(datetime(day.year, day.month, day.day, tzinfo=UTC), had_offset=True)
    if not _ISO_DATETIME.match(raw):
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return ParsedTimestamp(parsed.replace(tzinfo=UTC), had_offset=False)
    return ParsedTimestamp(parsed.astimezone(UTC), had_offset=True)


def parse_amount_cents(text: str) -> int | None:
    """Parse a plain decimal amount (``"12"``, ``"12.5"``, ``"-3.99"``) into integer cents.

    No currency symbols, thousands separators or exponents: those are where
    locale-dependent parsing goes wrong.
    """
    raw = text.strip()
    if not _AMOUNT.match(raw):
        return None
    negative = raw.startswith("-")
    whole, _, fraction = raw.lstrip("-").partition(".")
    cents = int(whole) * 100 + int(fraction.ljust(2, "0") or "0")
    return -cents if negative else cents
