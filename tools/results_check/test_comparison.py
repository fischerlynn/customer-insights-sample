"""Hand-worked cases for the model-versus-rule recalculation."""

from __future__ import annotations

import math
import sys
import unittest
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from comparison import Comparison, compare, fit, hits_at_k, mid_ranks, past_at, recent, solve, standardise  # noqa: E402
from recalc import Purchase  # noqa: E402

CUTOFF = datetime(2025, 1, 1, tzinfo=UTC)
EARLIER = CUTOFF - timedelta(days=180)


def buy(ref: str, when: datetime, cents: int = 1000, channel: str = "web") -> Purchase:
    return Purchase(ref, when, cents, "x", channel)


def scored(k: int, rule: int, model: int | None) -> Comparison:
    return Comparison(k=k, evaluated=k * 10, high_value=k, trained_on=k, rule_hits=rule, model_hits=model, brier=None)


class RankingTest(unittest.TestCase):
    def test_ties_share_the_middle_rank(self) -> None:
        self.assertEqual(mid_ranks([30, 10, 20, 20]), [4, 1, Fraction(5, 2), Fraction(5, 2)])

    def test_equal_scores_go_to_the_first_customer(self) -> None:
        self.assertEqual(hits_at_k([0.5, 0.5, 0.9], [True, False, False], 2), 1)
        self.assertEqual(hits_at_k([0.5, 0.5, 0.9], [False, True, False], 2), 0)

    def test_recent_means_at_most_120_days(self) -> None:
        rows = [buy("a", CUTOFF - timedelta(days=120)), buy("b", CUTOFF - timedelta(days=120, seconds=1)), buy("c", CUTOFF)]
        self.assertEqual(recent(past_at(rows, CUTOFF), CUTOFF), ["a"])


class VerdictTest(unittest.TestCase):
    def test_the_model_needs_ten_percent_more_than_the_rule(self) -> None:
        self.assertTrue(scored(20, 10, 11).learned)  # exactly 10% better
        self.assertFalse(scored(40, 20, 21).learned)  # 5% better
        self.assertFalse(scored(20, 10, 10).learned)
        self.assertFalse(scored(20, 0, 0).learned)
        self.assertFalse(scored(20, 0, None).learned)
        self.assertTrue(scored(20, 0, 1).learned)
        self.assertEqual(scored(36, 21, 30).gain, Fraction(3, 7))


class FitTest(unittest.TestCase):
    def test_solve(self) -> None:
        self.assertEqual(solve([[0.0, 2.0], [4.0, 0.0]], [6.0, 8.0]), [2.0, 3.0])

    def test_a_constant_column_is_left_alone(self) -> None:
        self.assertEqual(standardise([[1.0, 5.0], [3.0, 5.0]]), ([2.0, 5.0], [1.0, 1.0]))

    def test_symmetric_case_satisfies_its_one_equation(self) -> None:
        # x = -1 is never high value and x = 1 always is, twice each: the intercept is 0 by symmetry and the weight
        # solves w = 4 / (1 + e^w): the pull of four examples against the penalty on w.
        weights = fit([[-1.0, 1.0], [-1.0, 1.0], [1.0, 1.0], [1.0, 1.0]], [False, False, True, True])
        self.assertAlmostEqual(weights[1], 0, places=9)
        self.assertAlmostEqual(weights[0], 4 / (1 + math.exp(weights[0])), places=9)

    def test_no_signal_gives_the_base_rate(self) -> None:
        # The input says nothing, so the weight is 0 and the unpenalised intercept is log(3 / 1).
        weights = fit([[0.0, 1.0]] * 4, [True, True, True, False])
        self.assertAlmostEqual(weights[0], 0, places=9)
        self.assertAlmostEqual(weights[1], math.log(3), places=9)


class CompareTest(unittest.TestCase):
    @staticmethod
    def cohort(prefix: str, moment: datetime) -> list[Purchase]:
        """40 customers alike to the rule, except that 8 use the app, and only those spend in the next 180 days."""
        rows = []
        for i in range(40):
            app = i >= 32
            rows.append(buy(f"{prefix}{i:02d}", moment - timedelta(days=50), channel="app" if app else "web"))
            if app:
                rows.append(buy(f"{prefix}{i:02d}", moment + timedelta(days=10), 90000, "app"))
        return rows

    def test_a_signal_only_the_model_can_see(self) -> None:
        found = compare(self.cohort("a", EARLIER) + self.cohort("b", CUTOFF), CUTOFF)
        self.assertEqual((found.k, found.evaluated, found.trained_on), (4, 40, 40))
        # 80 customers are known at the cutoff and only the 8 app users spend after it, so all 8 are high value.
        self.assertEqual(found.high_value, 8)
        # Everyone ties under the rule, so it takes the first four, none of whom use the app.
        self.assertEqual(found.rule_hits, 0)
        self.assertEqual(found.model_hits, 4)
        self.assertTrue(found.learned)

    def test_what_happens_after_the_window_changes_nothing(self) -> None:
        rows = self.cohort("a", EARLIER) + self.cohort("b", CUTOFF)
        late = [buy(f"b{i:02d}", CUTOFF + timedelta(days=180), 99999900) for i in range(32)]
        self.assertEqual(compare(rows, CUTOFF), compare(rows + late, CUTOFF))

    def test_too_few_examples_fits_no_model(self) -> None:
        found = compare(self.cohort("b", CUTOFF), CUTOFF)
        self.assertEqual((found.trained_on, found.model_hits, found.brier), (0, None, None))
        self.assertFalse(found.learned)


if __name__ == "__main__":
    unittest.main()
