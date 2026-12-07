"""The median average order is stored and shown with two decimals, so it is compared at two decimals."""

from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_results  # noqa: E402
from comparison import compare  # noqa: E402
from test_results_check import fixture_purchases  # noqa: E402

from recalc import recalculate  # noqa: E402

MEDIAN = Fraction(1000125, 1000)  # 1,000.125 cents


def status(shown: str, kind: str) -> str:
    comparer = check_results.Comparer("f")
    comparer.number("x", shown, MEDIAN, kind)
    return comparer.lines[0].status


class MedianThresholdTest(unittest.TestCase):
    def test_compared_at_two_decimals_rounded_half_up(self) -> None:
        self.assertEqual(status("1,000.13", "median"), "MATCH")
        self.assertEqual(status("1,000.12", "median"), "DIFFER")
        self.assertEqual(status("1,000.125", "median"), "DIFFER")
        self.assertEqual(status("1,000.1", "median"), "DIFFER")

    def test_other_values_keep_three_decimals(self) -> None:
        self.assertEqual(status("1,000.125", "value"), "MATCH")
        self.assertEqual(status("1,000.13", "value"), "DIFFER")

    def test_only_the_average_order_trait_uses_two_decimals(self) -> None:
        result = recalculate(fixture_purchases())
        comparison = compare(fixture_purchases(), result.cutoff)
        by_key = {t.key: t for t in result.traits}
        high = replace(by_key["high_aov"], threshold=MEDIAN)
        result = replace(result, traits_by_label={**result.traits_by_label, high.label: high})
        expected, _, _ = check_results.evidence_expectations({"kind": "Trait", "label": high.label}, result, comparison)
        self.assertEqual(expected["Threshold"], (MEDIAN, "median"))
        other = by_key["multi_category"]
        expected, _, _ = check_results.evidence_expectations({"kind": "Trait", "label": other.label}, result, comparison)
        self.assertEqual(expected["Threshold"][1], "value")


if __name__ == "__main__":
    unittest.main()
