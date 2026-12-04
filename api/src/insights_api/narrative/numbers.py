"""Does every number in a sentence appear in the evidence it cites?

This is the cheapest strong check against a language model inventing figures.
A stated number matches a record value when it equals the value rounded to the
number of decimals the sentence used, written either as is, as a percentage of
a fraction (0.413 -> "41%" or "41.3%"), or in currency units for a ``*_cents``
value. Numbers inside a record's label (such as "first 30 days") also count,
since the label is part of the evidence.

Only digits are checked; numbers spelled out in words are not.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from insights_api.contracts import EvidenceRecord

_NUMBER = re.compile(
    r"(?<![\w.])[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?%?|(?<![\w.])[-+]?\d+(?:\.\d+)?%?"
)
_EPSILON = 1e-9


@dataclass(frozen=True, slots=True)
class StatedNumber:
    text: str
    value: float
    decimals: int
    percent: bool


def stated_numbers(sentence: str) -> list[StatedNumber]:
    found = []
    for match in _NUMBER.finditer(sentence):
        raw = match.group(0)
        percent = raw.endswith("%")
        digits = raw.rstrip("%").replace(",", "").lstrip("+")
        decimals = len(digits.partition(".")[2])
        found.append(StatedNumber(raw, float(digits), decimals, percent))
    return found


def _candidates(record: EvidenceRecord) -> Iterable[tuple[str, float]]:
    for key, value in record.values.items():
        if isinstance(value, bool) or not isinstance(value, int | float):
            continue
        yield key, float(value)
    if record.n is not None:
        yield "n", float(record.n)
    for stated in stated_numbers(record.label):
        yield "label", stated.value


def _close(stated: float, value: float, decimals: int) -> bool:
    return abs(abs(stated) - abs(value)) <= 0.5 * 10.0**-decimals + _EPSILON


def number_supported(number: StatedNumber, records: Sequence[EvidenceRecord]) -> bool:
    for record in records:
        for key, value in _candidates(record):
            forms = [value]
            if number.percent and abs(value) <= 1:
                forms.append(value * 100)
            if key.endswith("_cents"):
                forms.append(value / 100)
            if any(_close(number.value, form, number.decimals) for form in forms):
                return True
    return False


def unmatched_numbers(sentence: str, records: Sequence[EvidenceRecord]) -> list[str]:
    """The numbers in ``sentence`` that no cited record supports (empty means all match)."""
    return [n.text for n in stated_numbers(sentence) if not number_supported(n, records)]
