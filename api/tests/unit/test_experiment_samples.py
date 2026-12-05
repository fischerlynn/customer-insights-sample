"""The experiment files: committed bytes match the generator, and each behaves as described."""

from __future__ import annotations

from pathlib import Path

import pytest

from insights_api.analytics import build_profile
from insights_api.ingest import inspect_csv
from insights_api.synth.experiments import (
    PLANTED_FACTOR,
    PLANTED_TRAIT_KEY,
    SAMPLE_NAMES,
    sample_csv,
)

SAMPLES = Path(__file__).resolve().parents[3] / "samples"
LIFT_TOLERANCE = 0.1  # the planting is exact up to rounding of group sizes


@pytest.mark.parametrize("name", SAMPLE_NAMES)
def test_committed_sample_equals_generator_output(name: str) -> None:
    committed = (SAMPLES / f"{name}.csv").read_bytes()
    assert committed == sample_csv(name), (
        f"samples/{name}.csv is stale: run `python -m insights_api.synth.experiments ../samples`"
    )


def test_every_sample_is_described_in_the_readme() -> None:
    readme = (SAMPLES / "README.md").read_text(encoding="utf-8")
    for name in SAMPLE_NAMES:
        assert f"`{name}.csv`" in readme


def test_planted_trait_is_found_with_the_planted_lift() -> None:
    inspected = inspect_csv(sample_csv("planted-trait"))
    assert inspected.report.accepted
    profile = build_profile(inspected.rows)
    trait = next(t for t in profile.traits if t.key == PLANTED_TRAIT_KEY)
    assert not trait.suppressed
    assert trait.lift == pytest.approx(PLANTED_FACTOR, abs=LIFT_TOLERANCE)


def test_shuffled_history_fails_the_holdout() -> None:
    inspected = inspect_csv(sample_csv("shuffled-history"))
    assert inspected.report.accepted
    assert not build_profile(inspected.rows).holdout.passed
