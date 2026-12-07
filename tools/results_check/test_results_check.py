"""Hand-worked fixtures for the independent results check.

The main fixture: 100 customers before a cutoff of 2025-01-01 00:00 UTC (the last purchase is 2025-06-29 12:00,
so the data ends 2025-06-30 and the 180-day holdout starts 2025-01-01).

- A, c000-c009: 6 orders of $200 (categories x y z x y z, all through the app), first 2024-01-01, last 2024-12-15.
- B, c010-c039: 1 order of $50 (category x, in store) in December 2024; c039's is at 2024-12-31 23:59:59.
- C, c040-c099: 2 orders of $10 (category x; one in store, one on the web) in March 2024.
- c100 buys only at exactly the cutoff, so is not in the population.

Worked by hand: valuable = top ceil(10% of 100) = 10 = A; spend share 12,000 / 14,700 = 0.816.
Channel weights: store 30 + 60 * 1/2 = 60, web 30, app 10. Median average order: 60 x $10, 30 x $50, 10 x $200,
so the 50th and 51st are both $10 (1,000 cents); A and B are above it.
Traits (valuable / all): app majority, early breadth, 6+ orders, 3+ categories, tenure: 10 / 10, lift 10;
average order and recent: 10 / 40, lift 2.5; early repeat: 10 / 70, lift 10/7; store majority 0 / 30, web
majority 0 / 0 and 2+ channels 0 / 60 are suppressed.
Holdout traits: the first three at lift 10 by key: app majority, early breadth, 6+ orders; matched = A = 10.
Holdout spend: c000-c004 $100 each (c000's at exactly the cutoff), c010 $500, 94 customers $0. The 90th
percentile is at rank 89.1 of 0..99, between two zeros, so 0; high value = spend > 0: 6 customers.
Rates 5/10 and 6/100, lift 8.333.
Model versus rule: the customers who first bought at most 120 days before the cutoff are B, 30, so k = 3; only c010
of them is high value. Every B has one $50 order, so recency alone orders them: c039, then c010 and c011 on
reference order; the rule finds 1 of 3. At the earlier snapshot, 2024-07-05, nobody is recent (C first bought 126
days before), so no model is fitted: 0 of 3, which is 100% below the rule.
"""

from __future__ import annotations

import copy
import io
import json
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_results  # noqa: E402
from recalc import Purchase, TraitResult, percentile, recalculate, top_count  # noqa: E402


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def fixture_purchases() -> list[Purchase]:
    rows: list[Purchase] = []
    a_days = ["2024-01-01T10:00", "2024-01-05T10:00", "2024-06-01T10:00", "2024-09-01T10:00", "2024-12-01T10:00", "2024-12-15T10:00"]
    for i in range(10):
        ref = f"c{i:03d}"
        for day, category in zip(a_days, "xyzxyz", strict=True):
            rows.append(Purchase(ref, at(day), 20000, category, "app"))
        if i < 5:
            rows.append(Purchase(ref, at("2025-01-01T00:00:00" if i == 0 else "2025-03-01T10:00"), 10000, "x", "app"))
    for i in range(10, 40):
        when = "2024-12-31T23:59:59" if i == 39 else "2024-12-20T10:00"
        rows.append(Purchase(f"c{i:03d}", at(when), 5000, "x", "store"))
    rows.append(Purchase("c010", at("2025-06-29T12:00"), 50000, "x", "store"))
    for i in range(40, 100):
        rows.append(Purchase(f"c{i:03d}", at("2024-03-01T10:00"), 1000, "x", "store"))
        rows.append(Purchase(f"c{i:03d}", at("2024-03-10T10:00"), 1000, "x", "web"))
    rows.append(Purchase("c100", at("2025-01-01T00:00:00"), 500, "x", "web"))
    return rows


def write_csv(path: Path, rows: list[Purchase]) -> None:
    lines = ["customer_ref,occurred_at,amount,category,channel"]
    for p in sorted(rows, key=lambda r: (r.customer, r.at)):
        lines.append(f"{p.customer},{p.at:%Y-%m-%dT%H:%M:%SZ},{p.cents // 100}.{p.cents % 100:02d},{p.category},{p.channel}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def row(label: str, sv: str, sa: str, lift: str, nv: str, na: str) -> dict[str, Any]:
    return {"label": label, "suppressed": False, "share_valuable": sv, "share_all": sa, "lift": lift, "n_valuable": nv, "n_all": na}


def withheld(label: str) -> dict[str, Any]:
    return {"label": label, "suppressed": True, "share_valuable": None, "share_all": None, "lift": None, "n_valuable": None, "n_all": None}


EARLY_REPEAT = "Bought 2 or more times in their first 30 days"
HOLDOUT_LABEL = "Customers matching at least 2 of the top 3 traits before the cutoff, compared with everyone, on the following 180 days"


COMPARISON_LABEL = "Promising-customer scorers compared on customers with at most 120 days of history: model vs rule, precision at k"


def fixture_displayed() -> dict[str, Any]:
    top = ("100.0%", "10.0%", "×10.00", "10", "10")
    return {
        "account": "orchard-admin",
        "dataset": "Fixture history",
        "status": "Published",
        "export": "export-orchard-admin-1.csv",
        "summary": {
            "source": "template",
            "validation": "Validation passed (4 of 4 checks passed)",
            "notice": None,
            "sentences": [
                {"text": "10 customers make up the most valuable top 10%.", "evidence": [1]},
                {"text": f"'{EARLY_REPEAT}' is 1.4 times as common (100% against 70%).", "evidence": [3]},
                {"text": "The profile picked out high-value customers at 8.3 times the base rate.", "evidence": [2]},
            ],
        },
        "evidence": [
            {"number": 1, "label": "Most valuable customers", "kind": "Cohort", "n": "10", "suppressed": False,
             "values": {"Top share": "0.1", "Share of spend": "0.816", "Total customers": "100", "Valuable customers": "10"}},
            {"number": 2, "label": HOLDOUT_LABEL, "kind": "Holdout test", "n": "10", "suppressed": False,
             "values": {"Lift": "8.333", "Passed": "yes", "Threshold": "1.5", "Matched customers": "10",
                        "Evaluated customers": "100", "High value matched": "5", "Outcome rate matched": "0.5",
                        "Outcome rate all": "0.06"}},
            {"number": 3, "label": EARLY_REPEAT, "kind": "Trait", "n": "10", "suppressed": False,
             "values": {"Lift": "1.429", "N all": "70", "N valuable": "10", "Share all": "0.7", "Share valuable": "1",
                        "Threshold": "2", "Total customers": "100", "Valuable customers": "10"}},
            {"number": 4, "label": "Average order above the median of all customers", "kind": "Trait", "n": "10",
             "suppressed": False, "values": {"Lift": "2.5", "Threshold": "1,000", "N all": "40"}},
            {"number": 5, "label": "Bought through 2 or more channels", "kind": "Trait", "n": None, "suppressed": True, "values": {}},
            {"number": 6, "label": COMPARISON_LABEL, "kind": "Model comparison", "n": "30", "suppressed": False,
             "values": {"K": "3", "Method": "computed", "Evaluated customers": "30", "High value customers": "1",
                        "Trained on customers": "0", "Baseline precision at k": "0.333", "Challenger precision at k": "0",
                        "Relative gain": "-1", "Margin required": "0.1"}},
        ],
        "promising": {"in_use": "rule", "caption": "Precision at 3 on a later snapshot, 30 customers evaluated",
                      "rule_precision": "33.3%", "model_precision": "0.0%", "model_brier": "—"},
        "cohort": {"valuable": "10", "total": "100", "share": "10.0%"},
        "traits": [
            row("Placed most orders through the app channel", *top),
            row("Bought in 2 or more categories in their first 30 days", *top),
            row("Placed 6 or more orders", *top),
            row("Bought in 3 or more categories", *top),
            row("First bought at least 365 days ago", *top),
            row("Average order above the median of all customers", "100.0%", "40.0%", "×2.50", "10", "40"),
            row("Bought in the last 60 days", "100.0%", "40.0%", "×2.50", "10", "40"),
            row(EARLY_REPEAT, "100.0%", "70.0%", "×1.43", "10", "70"),
            withheld("Placed most orders through the store channel"),
            withheld("Placed most orders through the web channel"),
            withheld("Bought through 2 or more channels"),
        ],
        "holdout": {"verdict": "Passed", "lift": "×8.33", "threshold": "×1.50", "matched": "10",
                    "rate_matched": "50.0%", "rate_all": "6.0%"},
        "windows": {"built": "Jan 1, 2024 – Jan 1, 2025", "tested": "Jan 1, 2025 – Jun 30, 2025"},
    }


SKIP_KEYS = {"account", "dataset", "status", "export", "source", "kind"}


def mutations(node: Any, path: tuple[Any, ...] = ()) -> list[tuple[tuple[Any, ...], Any]]:
    """Every displayed number changed one at a time: (path, new leaf value)."""
    found: list[tuple[tuple[Any, ...], Any]] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key not in SKIP_KEYS:
                found += mutations(value, (*path, key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            found += mutations(value, (*path, index))
    elif isinstance(node, bool) or node is None:
        pass
    elif isinstance(node, int):
        found.append((path, node + 1))
    elif isinstance(node, str):
        for match in re.finditer(r"\d", node):
            digit = str((int(match.group()) + 1) % 10)
            found.append((path, node[: match.start()] + digit + node[match.end() :]))
    return found


def replaced(data: dict[str, Any], path: tuple[Any, ...], value: Any) -> dict[str, Any]:
    copied = copy.deepcopy(data)
    node: Any = copied
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return copied


class FixtureTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "try").mkdir()
        write_csv(self.root / "try" / "export-orchard-admin-1.csv", fixture_purchases())

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def check(self, displayed: dict[str, Any]) -> tuple[int, list[str]]:
        (self.root / "try" / "displayed-orchard-admin-1.json").write_text(json.dumps(displayed), encoding="utf-8")
        return check_results.run(self.root)


class RecalculationTest(unittest.TestCase):
    def test_hand_worked_fixture(self) -> None:
        result = recalculate(fixture_purchases())
        self.assertEqual(result.cutoff, at("2025-01-01T00:00:00"))
        self.assertEqual(result.data_end, at("2025-06-30T00:00:00"))
        self.assertEqual(result.total, 100)
        self.assertEqual(result.valuable, frozenset(f"c{i:03d}" for i in range(10)))
        self.assertEqual(result.spend_share, Fraction(12000, 14700))
        by_key = {t.key: t for t in result.traits}
        self.assertEqual((by_key["early_repeat"].n_valuable, by_key["early_repeat"].n_all), (10, 70))
        self.assertEqual(by_key["early_repeat"].lift, Fraction(10, 7))
        self.assertEqual(by_key["high_aov"].threshold, 1000)
        self.assertEqual(
            [t.key for t in result.traits][:5],
            ["channel_majority:app", "early_breadth", "frequent", "multi_category", "tenured"],
        )
        self.assertEqual(result.holdout.traits, ("channel_majority:app", "early_breadth", "frequent"))
        self.assertEqual((result.holdout.matched, result.holdout.high_value_matched, result.holdout.high_value_all), (10, 5, 6))
        self.assertTrue(result.holdout.passed)

    def test_cutoff_boundary(self) -> None:
        result = recalculate(fixture_purchases())
        # c100 bought only at exactly the cutoff: not in the population. c039 bought one second before: recent.
        recent = next(t for t in result.traits if t.key == "recent")
        self.assertIn("c039", recent.holders)
        self.assertNotIn("c100", {ref for t in result.traits for ref in t.holders})
        # c000's purchase at exactly the cutoff counts in the holdout, not before it.
        self.assertEqual(result.holdout.high_value_matched, 5)

    def test_first_midnight_after_a_purchase_at_midnight(self) -> None:
        rows = [Purchase("a", at("2025-06-01T00:00:00"), 100, "x", "web"), Purchase("a", at("2024-01-01T00:00"), 100, "x", "web")]
        self.assertEqual(recalculate(rows).data_end, at("2025-06-02T00:00:00"))

    def test_valuable_ties_go_to_the_reference_that_sorts_first(self) -> None:
        rows = [Purchase(ref, at("2024-01-01T10:00"), cents, "x", "web") for ref, cents in [("b", 500), ("a", 500), ("c", 100)]]
        rows.append(Purchase("c", at("2025-03-01T10:00"), 100, "x", "web"))
        self.assertEqual(recalculate(rows).valuable, frozenset({"a"}))
        self.assertEqual((top_count(3), top_count(10), top_count(11)), (1, 1, 2))

    def test_lift_ties_order_by_key_and_suppressed_last(self) -> None:
        keys = [t.key for t in recalculate(fixture_purchases()).traits]
        self.assertEqual(keys[5:8], ["high_aov", "recent", "early_repeat"])
        self.assertEqual(keys[8:], ["channel_majority:store", "channel_majority:web", "multi_channel"])

    def test_suppression_needs_ten_in_both_groups(self) -> None:
        def trait(nv: int, na: int) -> TraitResult:
            return TraitResult("k", "k", Fraction(0), nv, na, 20, 200, frozenset())

        self.assertTrue(trait(9, 100).suppressed)
        self.assertFalse(trait(10, 10).suppressed)

    def test_percentile_interpolates_linearly(self) -> None:
        self.assertEqual(percentile([30, 0, 20, 10], Fraction(90)), 27)
        self.assertEqual(percentile([5], Fraction(90)), 5)
        self.assertEqual(percentile([0] * 94 + [10000] * 5 + [50000], Fraction(90)), 0)

    def test_spend_equal_to_the_percentile_is_high_value(self) -> None:
        # Holdout spends 0, 10, 20, ..., 90 (cents): p90 = 81, so 90 alone is high value; with 81 present too, both.
        rows = []
        for i in range(10):
            rows.append(Purchase(f"c{i}", at("2024-06-01T10:00"), 100, "x", "web"))
            if i:
                rows.append(Purchase(f"c{i}", at("2025-03-01T10:00"), 10 * i, "x", "web"))
        self.assertEqual(recalculate(rows).holdout.high_value_all, 1)
        rows = [r if (r.customer, r.cents) != ("c8", 80) else Purchase("c8", r.at, 81, "x", "web") for r in rows]
        # Now 0, 10, ..., 70, 81, 90: p90 = 81 + 0.1 * 9 = 81.9, so still only 90.
        self.assertEqual(recalculate(rows).holdout.p90_cents, Fraction(819, 10))
        self.assertEqual(recalculate(rows).holdout.high_value_all, 1)
        rows = [r if (r.customer, r.cents) != ("c9", 90) else Purchase("c9", r.at, 81, "x", "web") for r in rows]
        # 0, 10, ..., 70, 81, 81: p90 = 81, and both spends of exactly 81 count.
        self.assertEqual(recalculate(rows).holdout.high_value_all, 2)

    def test_round_half_up(self) -> None:
        self.assertEqual(check_results.fixed(Fraction(1, 8) * 100, 1), "12.5")
        self.assertEqual(check_results.fixed(Fraction(1005, 1000), 2), "1.01")
        self.assertEqual(check_results.fixed(Fraction(1234567, 1), 0), "1,234,567")


class ComparisonTest(FixtureTest):
    def test_fixture_matches(self) -> None:
        code, out = self.check(fixture_displayed())
        self.assertEqual(code, 0, "\n".join(line for line in out if not line.startswith("MATCH")))
        self.assertTrue(out[-1].startswith("RESULTS-MATCH "))
        self.assertTrue(all(line.split(" ")[0] in {"MATCH", "UNCHECKED", "RESULTS-MATCH"} for line in out))

    def test_changing_any_displayed_number_differs(self) -> None:
        base = fixture_displayed()
        cases = mutations(base)
        self.assertGreater(len(cases), 100)
        for path, value in cases:
            with self.subTest(path=path, value=value):
                code, out = self.check(replaced(base, path, value))
                self.assertEqual(code, 1, f"{path} -> {value!r} was not caught")
                self.assertTrue(out[-1].startswith("RESULTS-DIFFER "))

    def test_suppressed_trait_with_numbers_differs(self) -> None:
        shown = fixture_displayed()
        shown["traits"][10] = row("Bought through 2 or more channels", "0.0%", "60.0%", "×0.00", "0", "60")
        code, out = self.check(shown)
        self.assertEqual(code, 1)
        self.assertTrue(any(line.startswith("DIFFER") and "withheld" in line for line in out))

    def test_number_without_counterpart_is_unchecked(self) -> None:
        shown = fixture_displayed()
        shown["evidence"].append({"number": 7, "label": "Something new over 120 days", "kind": "Something new",
                                  "n": "37", "suppressed": False, "values": {"K": "4", "Method": "rule"}})
        code, out = self.check(shown)
        self.assertEqual(code, 0)
        unchecked = [line for line in out if line.startswith("UNCHECKED ")]
        self.assertEqual(len(unchecked), 3)
        self.assertRegex(out[-1], r"^RESULTS-MATCH \d+ compared, 3 unchecked$")

    def test_main_prints_lines_and_exits_two_when_nothing_to_compare(self) -> None:
        shown = fixture_displayed()
        shown["export"] = None
        self.check(shown)
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = check_results.main(["check_results.py", str(self.root)])
        self.assertEqual(code, 2)
        self.assertNotIn("RESULTS-", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
