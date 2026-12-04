from __future__ import annotations

from datetime import UTC, datetime

import pytest

from insights_api.analytics import customer_insight
from insights_api.contracts import CustomerScore, ProfileResult, Tier, TraitResult


def trait(key: str, lift: float, suppressed: bool = False) -> TraitResult:
    return TraitResult(f"trait:{key}", key, f"Label {key}", 0.5, 0.2, lift, 50, 200, suppressed)


TRAITS = [
    trait("a", 3.0),
    trait("b", 2.5),
    trait("c", 2.0),
    trait("d", 1.5),
    trait("tiny", 9.0, True),
]


def customer(*keys: str) -> CustomerScore:
    when = datetime(2026, 1, 1, tzinfo=UTC)
    return CustomerScore("c_0000000001", (), 3, 9000, when, when, None, keys, {})


@pytest.mark.parametrize(
    ("keys", "score", "band"),
    [
        ((), 0, "low"),
        (("a",), 25, "low"),
        (("a", "b"), 50, "medium"),
        (("a", "b", "c"), 75, "high"),
        (("a", "b", "c", "d"), 100, "high"),
    ],
)
def test_score_and_band(keys: tuple[str, ...], score: int, band: str) -> None:
    insight = customer_insight(customer(*keys), TRAITS)
    assert (insight.score, insight.band) == (score, band)
    assert insight.provenance.tier is Tier.COMPUTED


def test_band_edges() -> None:
    three = TRAITS[:3]
    assert customer_insight(customer("a"), three).band == "low"  # 33
    assert customer_insight(customer("a", "b"), three).band == "high"  # 67


def test_suppressed_traits_never_count_or_get_cited() -> None:
    insight = customer_insight(customer("tiny", "a"), TRAITS)
    assert insight.score == 25
    cited = {key for claim in insight.claims for key in claim.evidence_keys}
    assert "trait:tiny" not in cited


def test_claims_cite_evidence() -> None:
    insight = customer_insight(customer("c", "a"), TRAITS)
    summary, *per_trait = insight.claims
    assert summary.text == "Matches 2 of the 4 profile traits."
    assert set(summary.evidence_keys) == {"trait:a", "trait:b", "trait:c", "trait:d"}
    assert [c.evidence_keys for c in per_trait] == [("trait:a",), ("trait:c",)]


def test_no_available_traits() -> None:
    insight = customer_insight(customer(), [trait("x", 2.0, True)])
    assert (insight.score, insight.band, insight.claims) == (0, "low", ())


def test_insight_for_a_real_customer(orchard_profile: ProfileResult) -> None:
    best = max(orchard_profile.customers, key=lambda c: len(c.matched_trait_keys))
    insight = customer_insight(best, orchard_profile.traits)
    assert insight.band == "high"
    keys = {e.key for e in orchard_profile.evidence}
    assert all(set(c.evidence_keys) <= keys for c in insight.claims)
