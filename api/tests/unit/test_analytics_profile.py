from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from insights_api.analytics import build_profile
from insights_api.analytics.features import snapshot
from insights_api.analytics.frame import build_frame, to_day
from insights_api.analytics.ranking import top_fraction_mask
from insights_api.analytics.traits import catalogue, evaluate_traits
from insights_api.contracts import (
    EvidenceKind,
    ProfileResult,
    PromisingMethod,
    TraitResult,
    TransactionRow,
)
from insights_api.evidence_notes import FIELD_NOTES
from insights_api.synth import generate_transactions

START = datetime(2025, 1, 1, tzinfo=UTC)


def row(ref: str, day: int, cents: int, category: str, channel: str = "web") -> TransactionRow:
    return TransactionRow(ref, START + timedelta(days=day, hours=10), cents, category, channel)


def tiny_rows() -> list[TransactionRow]:
    """20 customers: 2 big spenders and 4 small ones buy in 3 categories; 14 buy in one."""
    rows = []
    for ref in ("v1", "v2"):
        rows += [row(ref, d, 50_000, c) for d, c in ((1, "a"), (2, "b"), (3, "c"))]
    for ref in ("m1", "m2", "m3", "m4"):
        rows += [row(ref, d, 1_000, c) for d, c in ((1, "a"), (2, "b"), (3, "c"))]
    for i in range(14):
        rows.append(row(f"s{i:02d}", 5, 2_000, "a"))
    return rows


def tiny_traits(min_cell: int) -> dict[str, TraitResult]:
    frame = build_frame(tiny_rows())
    snap = snapshot(frame, to_day(START + timedelta(days=30)))
    valuable = top_fraction_mask(snap.spend, 0.10)
    traits, _ = evaluate_traits(catalogue(frame, snap), snap, valuable, min_cell=min_cell)
    return {t.key: t for t in traits}


def test_lift_arithmetic_on_hand_built_data() -> None:
    trait = tiny_traits(min_cell=1)["multi_category"]
    assert (trait.n_valuable, trait.n_all) == (2, 6)
    assert trait.share_valuable == pytest.approx(1.0)
    assert trait.share_all == pytest.approx(6 / 20)
    assert trait.lift == pytest.approx(1.0 / 0.3)


def test_suppression_at_the_threshold() -> None:
    assert not tiny_traits(min_cell=2)["multi_category"].suppressed
    suppressed = tiny_traits(min_cell=3)["multi_category"]
    assert suppressed.suppressed
    assert (
        suppressed.share_valuable,
        suppressed.lift,
        suppressed.n_valuable,
        suppressed.n_all,
    ) == (0, 0, 0, 0)


def test_suppressed_evidence_carries_no_numbers() -> None:
    frame = build_frame(tiny_rows())
    snap = snapshot(frame, to_day(START + timedelta(days=30)))
    _, evidence = evaluate_traits(
        catalogue(frame, snap), snap, top_fraction_mask(snap.spend, 0.1), min_cell=3
    )
    for draft in evidence:
        assert draft.kind is EvidenceKind.TRAIT
        if draft.suppressed:
            assert draft.values == {} and draft.n is None


def test_traits_ordered_by_lift_with_suppressed_last(orchard_profile: ProfileResult) -> None:
    active = [t for t in orchard_profile.traits if not t.suppressed]
    assert [t.lift for t in active] == sorted((t.lift for t in active), reverse=True)
    flags = [t.suppressed for t in orchard_profile.traits]
    assert flags == sorted(flags)


def test_build_profile_is_deterministic(harbor_profile: ProfileResult) -> None:
    assert build_profile(generate_transactions("harbor")) == harbor_profile


def test_windows_and_evidence_keys(orchard_profile: ProfileResult) -> None:
    assert orchard_profile.holdout_end - orchard_profile.cutoff == timedelta(days=180)
    keys = [e.key for e in orchard_profile.evidence]
    assert len(keys) == len(set(keys))
    assert orchard_profile.cohort_evidence_key in keys
    assert orchard_profile.holdout.evidence_key in keys
    assert orchard_profile.promising.evidence_key in keys
    assert {t.evidence_key for t in orchard_profile.traits} <= set(keys)


@pytest.mark.parametrize("fixture", ["orchard_profile", "harbor_profile"])
def test_both_tenants_pass_the_holdout(fixture: str, request: pytest.FixtureRequest) -> None:
    profile: ProfileResult = request.getfixturevalue(fixture)
    assert profile.holdout.passed
    assert profile.holdout.value >= profile.holdout.threshold
    assert profile.holdout.matched_customers >= 10


def test_model_gate_picks_learned_for_orchard(orchard_profile: ProfileResult) -> None:
    comparison = orchard_profile.promising
    assert comparison.method is PromisingMethod.LEARNED
    assert comparison.challenger_precision_at_k >= comparison.baseline_precision_at_k * 1.1
    assert comparison.challenger_brier is not None


def test_model_gate_picks_rule_for_harbor(harbor_profile: ProfileResult) -> None:
    comparison = harbor_profile.promising
    assert comparison.method is PromisingMethod.COMPUTED
    assert "simpler rule is used" in comparison.reason


def test_customers_scored_at_end_of_data(orchard_profile: ProfileResult) -> None:
    customers = orchard_profile.customers
    assert len(customers) == 2500
    promising = [c for c in customers if "promising" in c.segments]
    assert promising and all(c.promising_score is not None for c in promising)
    assert sum("valuable" in c.segments for c in customers) == 250
    allowed = {t.key for t in orchard_profile.traits if not t.suppressed}
    assert all(set(c.matched_trait_keys) <= allowed for c in customers)


def noise_rows(seed: int = 5) -> list[TransactionRow]:
    """Every customer behaves identically at random: the past says nothing about the future."""
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(1500):
        day = 0.0
        while (day := day + float(rng.exponential(25))) < 900:
            rows.append(
                TransactionRow(
                    f"c_{i:05d}n",
                    START + timedelta(days=day),
                    int(rng.integers(500, 20_000)),
                    str(rng.choice(["a", "b", "c", "d", "e", "f"])),
                    str(rng.choice(["web", "app", "store"])),
                )
            )
    return rows


def test_holdout_fails_on_pure_noise() -> None:
    profile = build_profile(noise_rows())
    assert not profile.holdout.passed
    assert profile.holdout.value < profile.holdout.threshold


def test_empty_input_is_an_error() -> None:
    with pytest.raises(ValueError, match="zero transactions"):
        build_profile([])


@pytest.mark.parametrize("fixture", ["orchard_profile", "harbor_profile"])
def test_every_evidence_field_has_a_definition(
    fixture: str, request: pytest.FixtureRequest
) -> None:
    """The decision model is sent a definition per field, so a new field needs a note."""
    profile: ProfileResult = request.getfixturevalue(fixture)
    kinds_seen = set()
    for draft in profile.evidence:
        kinds_seen.add(draft.kind)
        missing = set(draft.values) - set(FIELD_NOTES[draft.kind])
        assert not missing, f"{draft.kind.value} evidence has fields without a note: {missing}"
    assert kinds_seen == set(EvidenceKind) == set(FIELD_NOTES)
