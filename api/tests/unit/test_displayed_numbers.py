"""Numbers as the page shows them, and which traits count toward a customer's profile fit.

The page rounds an evidence value once (at most three decimals). A value stored
already rounded to four decimals is rounded twice and can show the wrong last
digit: 216 of 1,793 is 0.12047, which shows as 0.120, not 0.121.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from types import SimpleNamespace
from typing import cast

import numpy as np

from insights_api.analytics import customer_insight
from insights_api.analytics.features import Snapshot
from insights_api.analytics.frame import BoolArray
from insights_api.analytics.holdout import run_holdout
from insights_api.analytics.profile import _cohort
from insights_api.analytics.promising import COMPARISON_KEY, _evidence
from insights_api.analytics.traits import TraitDefinition, evaluate_traits
from insights_api.contracts import (
    CustomerScore,
    ModelComparison,
    ProfileParams,
    ProfileResult,
    PromisingMethod,
    TraitResult,
)

PARAMS = ProfileParams()
TOTAL = 1_793
PART = 216  # PART / TOTAL = 0.120468..., stored to 4 decimals as 0.1205
SHOWN_PLACES = 3


def shown(value: float | int | str) -> Decimal:
    """What the page shows: Intl rounds the number's shortest decimal form, half away from 0."""
    assert isinstance(value, float | int)
    return Decimal(repr(value)).quantize(Decimal(1).scaleb(-SHOWN_PLACES), rounding=ROUND_HALF_UP)


def true(value: Fraction) -> Decimal:
    """The exact value rounded once, half up."""
    scaled = value * 10**SHOWN_PLACES
    return Decimal(int(scaled + Fraction(1, 2))).scaleb(-SHOWN_PLACES)


def first(count: int, size: int = TOTAL) -> BoolArray:
    mask = np.zeros(size, dtype=bool)
    mask[:count] = True
    return mask


def fake_snapshot(**arrays: object) -> Snapshot:
    return cast(Snapshot, SimpleNamespace(known=np.ones(TOTAL, dtype=bool), **arrays))


def test_trait_shares_and_lift_are_rounded_once() -> None:
    holders = first(PART)
    definition = TraitDefinition("t", "A trait", 1, lambda _: holders)
    valuable = first(200)
    _, evidence = evaluate_traits((definition,), fake_snapshot(), valuable, min_cell=10)
    values = evidence[0].values
    assert shown(values["share_all"]) == true(Fraction(PART, TOTAL)) == Decimal("0.120")
    assert shown(values["share_valuable"]) == true(Fraction(200, 200))
    assert shown(values["lift"]) == true(Fraction(1) / Fraction(PART, TOTAL))


def test_holdout_rates_and_lift_are_rounded_once() -> None:
    fits = first(300)
    definitions = {key: TraitDefinition(key, key, 1, lambda _: fits) for key in ("a", "b")}
    traits = tuple(
        TraitResult(f"trait:{key}", key, key, 0.5, 0.25, 2.0, 50, 100, suppressed=False)
        for key in ("a", "b")
    )
    spend = np.where(first(PART), 100.0, 0.0)  # the first PART customers are high-value later
    _, evidence = run_holdout(fake_snapshot(), definitions, traits, spend, PARAMS)
    rate_all = Fraction(PART, TOTAL)
    rate_matched = Fraction(PART, 300)
    assert shown(evidence.values["outcome_rate_all"]) == true(rate_all) == Decimal("0.120")
    assert shown(evidence.values["outcome_rate_matched"]) == true(rate_matched)
    assert shown(evidence.values["lift"]) == true(rate_matched / rate_all)


def test_cohort_share_of_spend_is_rounded_once() -> None:
    snap = fake_snapshot(spend=np.ones(TOTAL))
    _, evidence = _cohort(snap, first(PART), PARAMS)
    assert shown(evidence.values["share_of_spend"]) == true(Fraction(PART, TOTAL))


def test_promising_precisions_and_gain_are_rounded_once() -> None:
    baseline, challenger = PART / TOTAL, 0.15
    comparison = ModelComparison(
        COMPARISON_KEY,
        PromisingMethod.LEARNED,
        "reason",
        100,
        "rule",
        baseline,
        "model",
        challenger,
        0.1204,
        PARAMS.model_margin,
        TOTAL,
    )
    evidence = _evidence(comparison, first(PART), 500, PARAMS)
    assert shown(evidence.values["baseline_precision_at_k"]) == true(Fraction(PART, TOTAL))
    gain = (Fraction(challenger) - Fraction(PART, TOTAL)) / Fraction(PART, TOTAL)
    assert shown(evidence.values["relative_gain"]) == true(gain)


# --- profile fit (F4) ---------------------------------------------------------


def trait(key: str, lift: float, suppressed: bool = False) -> TraitResult:
    return TraitResult(f"trait:{key}", key, f"Label {key}", 0.5, 0.2, lift, 50, 200, suppressed)


FIT_TRAITS = [trait("a", 3.0), trait("b", 2.0), trait("tiny", 9.0, True)]
NOT_FIT = [trait("store", 0.39), trait("even", 1.0)]


def customer(*keys: str) -> CustomerScore:
    when = datetime(2026, 1, 1, tzinfo=UTC)
    return CustomerScore("c_0000000001", (), 3, 9000, when, when, None, keys, {})


def test_traits_valuable_customers_have_less_often_do_not_raise_fit() -> None:
    insight = customer_insight(customer("a", "store", "even"), [*FIT_TRAITS, *NOT_FIT])
    assert insight.score == 50
    summary, *per_trait = insight.claims
    assert summary.text.startswith("Matches 1 of the 2 ")
    cited = {key for claim in insight.claims for key in claim.evidence_keys}
    assert cited == {"trait:a", "trait:b"}
    assert [c.evidence_keys for c in per_trait] == [("trait:a",)]


def test_fit_explanation_says_which_traits_count() -> None:
    detail = customer_insight(customer(), FIT_TRAITS).provenance.detail or ""
    assert "lift above 1" in detail
    assert "more common among the most valuable customers" in detail


def test_stored_matches_only_name_fit_traits(orchard_profile: ProfileResult) -> None:
    fit = {t.key for t in orchard_profile.traits if not t.suppressed and t.lift > 1}
    assert any(not t.suppressed and t.lift <= 1 for t in orchard_profile.traits)
    for scored in orchard_profile.customers:
        assert set(scored.matched_trait_keys) <= fit


def test_customers_list_counts_only_fit_traits() -> None:
    from insights_api.models import Profile, ProfileCustomer
    from insights_api.services import customers as service

    stored = [
        {"evidence_id": "e", **{k: getattr(t, k) for k in TraitResult.__dataclass_fields__}}
        for t in [*FIT_TRAITS, *NOT_FIT]
    ]
    profile = Profile(traits=stored)
    when = datetime(2026, 1, 1, tzinfo=UTC)
    row = ProfileCustomer(
        customer_ref="c_0000000001",
        segments=[],
        orders=3,
        total_spend_cents=9000,
        last_purchase_at=when,
        promising_score=None,
        matched_trait_keys=["a", "tiny", "store", "even"],
    )
    fields = service._summary_fields(row, service._fit_keys(profile))
    assert fields["matched_traits"] == 1
