"""Compares what the browser displayed for a profile with an independent recalculation from its exported CSV.

Usage: python tools/results_check/check_results.py <WALK_OUT folder>

Reads every displayed-*.json below the folder that names an export, recalculates the profile from that CSV
(see recalc.py and comparison.py; the product's analytics code is never used) and prints one line per comparison:

    MATCH|DIFFER|UNCHECKED <file> <field>: shown <text>, recalculated <value>

then `RESULTS-MATCH <n> compared, <m> unchecked` (exit 0) or `RESULTS-DIFFER ...` (exit 1). Exit 2 when there
was nothing to compare.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from comparison import MARGIN, MIN_EVALUATED, RECENT_TENURE, Comparison, compare  # noqa: E402
from recalc import (  # noqa: E402
    HOLDOUT_DAYS,
    HOLDOUT_MIN_MATCHES,
    HOLDOUT_TRAITS,
    PASS_LIFT,
    TOP_SHARE,
    Result,
    TraitResult,
    read_csv,
    recalculate,
)

MATCH, DIFFER, UNCHECKED = "MATCH", "DIFFER", "UNCHECKED"
SHARE_PLACES, LIFT_PLACES, VALUE_PLACES = 1, 2, 3
# The median average order (cents) is stored and shown with two decimals by design.
MEDIAN_PLACES = 2
MEDIAN_TRAIT = "high_aov"
TRAIT_NUMBERS = ("share_valuable", "share_all", "lift", "n_valuable", "n_all")
NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(%?)")
SPACES = re.compile(r"[\s\u00a0\u202f]+")
WITHHELD = "withheld: no number may be shown"
# The README's "four checks on the written summary".
SUMMARY_CHECKS = 4


@dataclass(frozen=True, slots=True)
class Line:
    status: str
    file: str
    field: str
    shown: object
    recalculated: object

    def __str__(self) -> str:
        return f"{self.status} {self.file} {self.field}: shown {self.shown!r}, recalculated {self.recalculated}"


def round_half_up(value: Fraction, places: int) -> Fraction:
    scale = 10**places
    magnitude = (abs(value) * scale + Fraction(1, 2)).__floor__()
    return Fraction(magnitude if value >= 0 else -magnitude, scale)


def fixed(value: Fraction, places: int) -> str:
    """`value` rounded half up to `places` decimals, with thousands separators."""
    rounded = round_half_up(value, places)
    whole, part = divmod(int(abs(rounded) * 10**places), 10**places)
    text = f"{whole:,}" + (f".{part:0{places}d}" if places else "")
    return f"-{text}" if rounded < 0 else text


def parse_number(text: object) -> Fraction | None:
    if not isinstance(text, str):
        return None
    cleaned = SPACES.sub("", text).replace(",", "").replace("×", "").replace("%", "").replace("−", "-")
    if not re.fullmatch(r"-?\d+(\.\d+)?", cleaned):
        return None
    try:
        return Fraction(Decimal(cleaned))
    except InvalidOperation:
        return None


def decimals_of(text: str) -> int:
    match = re.search(r"\.(\d+)", text)
    return len(match.group(1)) if match else 0


def show_date(moment: datetime) -> str:
    return f"{moment:%b} {moment.day}, {moment.year}"


def label_numbers(text: str) -> list[Fraction]:
    return [Fraction(Decimal((whole + frac).replace(",", ""))) for whole, frac, _ in NUMBER.findall(text)]


class Comparer:
    def __init__(self, file: str) -> None:
        self.file = file
        self.lines: list[Line] = []

    def add(self, status: str, field: str, shown: object, recalculated: object) -> None:
        self.lines.append(Line(status, self.file, field, shown, recalculated))

    def unchecked(self, field: str, shown: object) -> None:
        self.add(UNCHECKED, field, shown, "no counterpart")

    def number(self, field: str, shown: object, expected: Fraction | int | None, kind: str) -> None:
        """kind: count, share (percentage, one decimal), lift (×, two decimals), value (at most three decimals),
        median (at most two decimals)."""
        if expected is None:
            self.unchecked(field, shown)
            return
        exact = Fraction(expected)
        if kind == "count":
            want, text = exact, fixed(exact, 0)
        elif kind == "share":
            want, text = round_half_up(exact * 100, SHARE_PLACES), f"{fixed(exact * 100, SHARE_PLACES)}%"
        elif kind == "lift":
            want, text = round_half_up(exact, LIFT_PLACES), f"×{fixed(exact, LIFT_PLACES)}"
        else:
            places_allowed = MEDIAN_PLACES if kind == "median" else VALUE_PLACES
            want = round_half_up(exact, places_allowed)
            text = fixed(exact, places_allowed).rstrip("0").rstrip(".")
        got = parse_number(shown)
        ok = got is not None and got == want and isinstance(shown, str)
        if ok and isinstance(shown, str):
            places = decimals_of(shown)
            if kind == "count" and places:
                ok = False
            elif kind == "share":
                ok = places == SHARE_PLACES and shown.strip().endswith("%")
            elif kind == "lift":
                ok = places == LIFT_PLACES
            elif kind == "value":
                ok = places <= VALUE_PLACES
            elif kind == "median":
                ok = places <= MEDIAN_PLACES
        self.add(MATCH if ok else DIFFER, field, shown, text)

    def text(self, field: str, shown: object, expected: str) -> None:
        normal = SPACES.sub(" ", shown).strip() if isinstance(shown, str) else shown
        self.add(MATCH if normal == expected else DIFFER, field, shown, expected)


def check_cohort(c: Comparer, shown: dict[str, Any], result: Result) -> None:
    c.number("cohort.valuable", shown.get("valuable"), len(result.valuable), "count")
    c.number("cohort.total", shown.get("total"), result.total, "count")
    c.number("cohort.share", shown.get("share"), Fraction(len(result.valuable), result.total), "share")


def check_trait_row(c: Comparer, where: str, row: dict[str, Any], trait: TraitResult) -> None:
    c.text(f"{where}.suppressed", "yes" if row.get("suppressed") else "no", "yes" if trait.suppressed else "no")
    if trait.suppressed or row.get("suppressed"):
        for name in TRAIT_NUMBERS:
            if row.get(name) is not None:
                c.add(DIFFER, f"{where}.{name}", row.get(name), WITHHELD)
        return
    c.number(f"{where}.share_valuable", row.get("share_valuable"), trait.share_valuable, "share")
    c.number(f"{where}.share_all", row.get("share_all"), trait.share_all, "share")
    c.number(f"{where}.lift", row.get("lift"), trait.lift, "lift")
    c.number(f"{where}.n_valuable", row.get("n_valuable"), trait.n_valuable, "count")
    c.number(f"{where}.n_all", row.get("n_all"), trait.n_all, "count")


def check_traits(c: Comparer, rows: list[dict[str, Any]], result: Result) -> None:
    for index, row in enumerate(rows):
        label = str(row.get("label", ""))
        where = f"traits[{index}] {label!r}"
        trait = result.traits_by_label.get(label)
        if trait is not None:
            check_trait_row(c, where, row, trait)
            continue
        shown = [name for name in TRAIT_NUMBERS if row.get(name) is not None]
        for name in shown:
            c.unchecked(f"{where}.{name}", row.get(name))
        if not shown:
            c.unchecked(where, "a trait the specification does not define")
    shown_labels = [str(row.get("label", "")) for row in rows]
    for trait in result.traits:
        if trait.label not in shown_labels:
            c.add(DIFFER, f"traits {trait.label!r}", None, "a trait the specification requires")
    order_shown = [label for label in shown_labels if label in result.traits_by_label]
    c.text("traits.order", " | ".join(order_shown), " | ".join(t.label for t in result.traits))


def check_holdout(c: Comparer, shown: dict[str, Any], result: Result) -> None:
    h = result.holdout
    c.text("holdout.verdict", shown.get("verdict"), "Passed" if h.passed else "Failed")
    c.number("holdout.lift", shown.get("lift"), h.lift, "lift")
    c.number("holdout.threshold", shown.get("threshold"), PASS_LIFT, "lift")
    c.number("holdout.matched", shown.get("matched"), h.matched, "count")
    c.number("holdout.rate_matched", shown.get("rate_matched"), h.rate_matched, "share")
    c.number("holdout.rate_all", shown.get("rate_all"), h.rate_all, "share")


def check_windows(c: Comparer, shown: dict[str, Any], result: Result) -> None:
    c.text("windows.built", shown.get("built"), f"{show_date(result.first_purchase)} – {show_date(result.cutoff)}")
    c.text("windows.tested", shown.get("tested"), f"{show_date(result.cutoff)} – {show_date(result.data_end)}")


Expected = dict[str, tuple[Fraction | int, str]]


def evidence_expectations(
    record: dict[str, Any], result: Result, comparison: Comparison
) -> tuple[Expected, int | None, str | None]:
    """Each evidence value's recalculated counterpart {name: (value, kind)}, the expected n and `Passed` text."""
    kind = record.get("kind")
    if kind == "Cohort":
        cohort: Expected = {
            "Total customers": (result.total, "count"),
            "Valuable customers": (len(result.valuable), "count"),
            "Top share": (TOP_SHARE, "value"),
            "Share of spend": (result.spend_share, "value"),
        }
        return cohort, len(result.valuable), None
    if kind == "Holdout test":
        h = result.holdout
        holdout: Expected = {
            "Lift": (h.lift, "value"),
            "Threshold": (PASS_LIFT, "value"),
            "Matched customers": (h.matched, "count"),
            "Evaluated customers": (h.evaluated, "count"),
            "High value matched": (h.high_value_matched, "count"),
            "Outcome rate matched": (h.rate_matched, "value"),
            "Outcome rate all": (h.rate_all, "value"),
        }
        return holdout, h.matched, "yes" if h.passed else "no"
    if kind == "Trait":
        trait = result.traits_by_label.get(str(record.get("label", "")))
        if trait is None or trait.suppressed or trait.lift is None:
            return {}, None, None
        values: Expected = {
            "Lift": (trait.lift, "value"),
            "N all": (trait.n_all, "count"),
            "N valuable": (trait.n_valuable, "count"),
            "Share all": (trait.share_all, "value"),
            "Share valuable": (trait.share_valuable, "value"),
            "Threshold": (trait.threshold, "median" if trait.key == MEDIAN_TRAIT else "value"),
            "Total customers": (trait.total, "count"),
            "Valuable customers": (trait.valuable, "count"),
        }
        return values, trait.n_valuable, None
    if kind == "Model comparison":
        scores: Expected = {
            "K": (comparison.k, "count"),
            "Evaluated customers": (comparison.evaluated, "count"),
            "High value customers": (comparison.high_value, "count"),
            "Trained on customers": (comparison.trained_on, "count"),
            "Baseline precision at k": (comparison.rule_precision, "value"),
            "Challenger precision at k": (comparison.model_precision, "value"),
            "Relative gain": (comparison.gain, "value"),
            "Margin required": (MARGIN, "value"),
        }
        if comparison.brier is not None:
            scores["Challenger brier"] = (Fraction(comparison.brier), "value")
        return scores, comparison.evaluated, None
    return {}, None, None


def check_evidence(
    c: Comparer,
    records: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    result: Result,
    comparison: Comparison,
) -> None:
    row_labels = {str(row.get("label", "")) for row in rows}
    for index, record in enumerate(records):
        label = str(record.get("label", ""))
        where = f"evidence[{record.get('number')}] {label!r}"
        kind = record.get("kind")
        if record.get("number") != index + 1:
            c.add(DIFFER, f"{where}.number", record.get("number"), f"{index + 1} (records are numbered in order)")
        if kind == "Trait":
            trait = result.traits_by_label.get(label)
            if trait is None and label not in row_labels:
                c.add(DIFFER, f"{where}.label", label, "no trait in the profile has this label")
            if trait is not None:
                c.text(f"{where}.suppressed", "yes" if record.get("suppressed") else "no", "yes" if trait.suppressed else "no")
                if trait.suppressed or record.get("suppressed"):
                    if record.get("n") is not None:
                        c.add(DIFFER, f"{where}.n", record.get("n"), WITHHELD)
                    for name, value in (record.get("values") or {}).items():
                        c.add(DIFFER, f"{where}.{name}", value, WITHHELD)
                    continue
        elif kind == "Holdout test":
            wanted = f"at least {HOLDOUT_MIN_MATCHES} of the top {HOLDOUT_TRAITS} traits, {HOLDOUT_DAYS} days"
            numbers = label_numbers(label)
            if numbers:
                same = numbers == [Fraction(HOLDOUT_MIN_MATCHES), Fraction(HOLDOUT_TRAITS), Fraction(HOLDOUT_DAYS)]
                c.add(MATCH if same else DIFFER, f"{where}.label", label, wanted)
        elif kind == "Model comparison":
            same = label_numbers(label) == [Fraction(RECENT_TENURE.days)]
            c.add(MATCH if same else DIFFER, f"{where}.label", label, f"{RECENT_TENURE.days} days of history")
            hidden = comparison.evaluated < MIN_EVALUATED
            c.text(f"{where}.suppressed", "yes" if record.get("suppressed") else "no", "yes" if hidden else "no")
            if hidden or record.get("suppressed"):
                for name, value in [("n", record.get("n")), *(record.get("values") or {}).items()]:
                    if value is not None:
                        c.add(DIFFER, f"{where}.{name}", value, WITHHELD)
                continue
        else:
            for number in NUMBER.findall(label):
                c.unchecked(f"{where}.label", "".join(number))
        values, n, passed = evidence_expectations(record, result, comparison)
        if record.get("n") is not None:
            c.number(f"{where}.n", record.get("n"), n, "count")
        for name, value in (record.get("values") or {}).items():
            if name == "Passed" and passed is not None:
                c.text(f"{where}.{name}", value, passed)
            elif name == "Method" and kind == "Model comparison":
                c.text(f"{where}.{name}", value, "learned" if comparison.learned else "computed")
            elif name in values:
                expected, value_kind = values[name]
                c.number(f"{where}.{name}", value, expected, value_kind)
            elif parse_number(value) is not None:
                c.unchecked(f"{where}.{name}", value)


def check_promising(c: Comparer, shown: dict[str, Any], comparison: Comparison) -> None:
    """The model-versus-rule card: which one is in use, both scores, and the sentences that explain the choice."""
    learned = comparison.learned
    margin = f"{fixed(MARGIN * 100, 0)}%"
    c.text("promising.in_use", shown.get("in_use"), "model" if learned else "rule")
    c.text(
        "promising.caption",
        shown.get("caption"),
        f"Precision at {comparison.k:,} on a later snapshot, {comparison.evaluated:,} customers evaluated",
    )
    c.number("promising.rule_precision", shown.get("rule_precision"), comparison.rule_precision, "share")
    c.number("promising.model_precision", shown.get("model_precision"), comparison.model_precision, "share")
    if comparison.brier is None:
        c.text("promising.model_brier", shown.get("model_brier"), "—")
        return
    c.number("promising.model_brier", shown.get("model_brier"), Fraction(comparison.brier), "value")
    percent = fixed(abs(comparison.gain) * 100, 0)
    change = "the same as the rule's" if percent == "0" else (
        f"{percent}% {'higher' if comparison.gain > 0 else 'lower'} than the rule's"
    )
    c.text(
        "promising.statement",
        shown.get("statement"),
        f"The learned model is used. Its precision was {change}, clearing the required margin of "
        f"at least {margin} higher than the rule's."
        if learned
        else f"The rule is used. The learned model's precision was {change}, short of the required margin of "
        f"at least {margin} higher than the rule's, so it did not earn its place.",
    )
    sign = "-" if comparison.gain < 0 and percent != "0" else "+"
    ending = (
        f"it clears the required {margin} margin, so the model is used."
        if learned
        else f"it does not clear the required {margin} margin, so the simpler rule is used."
    )
    model, rule = fixed(comparison.model_precision, 2), fixed(comparison.rule_precision, 2)
    c.text("promising.reason", shown.get("reason"), f"Model precision {model} vs rule {rule} ({sign}{percent}%); {ending}")


def candidates(record: dict[str, Any]) -> list[Fraction]:
    found = [parse_number(text) for text in [record.get("n"), *(record.get("values") or {}).values()]]
    return [value for value in found if value is not None] + label_numbers(str(record.get("label", "")))


def check_summary(c: Comparer, summary: dict[str, Any], records: list[dict[str, Any]]) -> None:
    by_number = {record.get("number"): record for record in records}
    for index, sentence in enumerate(summary.get("sentences") or []):
        text = str(sentence.get("text", ""))
        cited = list(sentence.get("evidence") or [])
        where = f"summary.sentences[{index}]"
        for number in cited:
            if number not in by_number:
                c.add(DIFFER, f"{where}.evidence", number, "no evidence record has that number")
        pool = [value for number in cited if number in by_number for value in candidates(by_number[number])]
        cites = ", ".join(str(number) for number in cited) or "none"
        for whole, frac, percent in NUMBER.findall(text):
            value = Fraction(Decimal((whole + frac).replace(",", "")))
            places = len(frac) - 1 if frac else 0
            # A percentage must round from a share (0 to 1) in the cited records.
            source = next(
                (
                    candidate
                    for candidate in pool
                    if (not percent or 0 <= candidate <= 1)
                    and round_half_up(candidate * 100 if percent else candidate, places) == value
                ),
                None,
            )
            shown = f"{whole}{frac}{percent}"
            if source is None:
                c.add(DIFFER, where, shown, f"not in the cited evidence ({cites})")
            else:
                c.add(MATCH, where, shown, f"rounds from {float(source):g} in evidence {cites}")
    validation = str(summary.get("validation") or "")
    if NUMBER.search(validation):
        if validation.startswith("Validation passed"):
            wanted = f"Validation passed ({SUMMARY_CHECKS} of {SUMMARY_CHECKS} checks passed)"
            c.text("summary.validation", validation, wanted)
        else:
            c.unchecked("summary.validation", validation)


def compare_file(path: Path, root: Path) -> list[Line]:
    data = json.loads(path.read_text(encoding="utf-8"))
    c = Comparer(str(path.relative_to(root)))
    export = path.parent / str(data["export"])
    if not export.is_file():
        c.add(DIFFER, "export", data["export"], "the export file is missing")
        return c.lines
    try:
        purchases = read_csv(export)
        result = recalculate(purchases)
        comparison = compare(purchases, result.cutoff)
    except (ValueError, KeyError) as error:
        c.add(DIFFER, "export", data["export"], f"cannot recalculate: {error}")
        return c.lines
    check_cohort(c, data.get("cohort") or {}, result)
    check_traits(c, data.get("traits") or [], result)
    check_holdout(c, data.get("holdout") or {}, result)
    check_windows(c, data.get("windows") or {}, result)
    records = data.get("evidence") or []
    check_evidence(c, records, data.get("traits") or [], result, comparison)
    # Records made before the walkthrough captured the card do not have it.
    if "promising" in data:
        check_promising(c, data["promising"] or {}, comparison)
    check_summary(c, data.get("summary") or {}, records)
    return c.lines


def displayed_files(root: Path) -> list[Path]:
    found = []
    for path in sorted(root.rglob("displayed-*.json")):
        try:
            if json.loads(path.read_text(encoding="utf-8")).get("export"):
                found.append(path)
        except (OSError, ValueError, AttributeError):
            continue
    return found


def run(root: Path) -> tuple[int, list[str]]:
    lines: list[Line] = []
    for path in displayed_files(root):
        lines.extend(compare_file(path, root))
    out = [str(line) for line in lines]
    compared = sum(line.status != UNCHECKED for line in lines)
    unchecked = sum(line.status == UNCHECKED for line in lines)
    differ = sum(line.status == DIFFER for line in lines)
    if compared == 0:
        return 2, out
    if differ:
        out.append(f"RESULTS-DIFFER {differ} of {compared} compared differ, {unchecked} unchecked")
        return 1, out
    out.append(f"RESULTS-MATCH {compared} compared, {unchecked} unchecked")
    return 0, out


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: check_results.py <WALK_OUT folder>", file=sys.stderr)
        return 2
    code, out = run(Path(argv[1]))
    for line in out:
        print(line)
    if code == 2:
        print("Nothing to compare: no displayed profile with an export was found.", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
