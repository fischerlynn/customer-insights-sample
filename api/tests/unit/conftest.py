"""Shared fixtures for the pure analysis tests (no database, no network)."""

from __future__ import annotations

import pytest

from insights_api.analytics import build_profile
from insights_api.contracts import EvidenceKind, EvidenceRecord, ProfileResult
from insights_api.synth import generate_transactions


@pytest.fixture(scope="session")
def orchard_profile() -> ProfileResult:
    return build_profile(generate_transactions("orchard"))


@pytest.fixture(scope="session")
def harbor_profile() -> ProfileResult:
    return build_profile(generate_transactions("harbor"))


@pytest.fixture
def evidence() -> dict[str, EvidenceRecord]:
    """A small, hand-written evidence set keyed by id, including one suppressed record."""
    records = [
        EvidenceRecord(
            "ev-cohort",
            EvidenceKind.COHORT,
            "Most valuable customers",
            {
                "total_customers": 2000,
                "valuable_customers": 200,
                "top_share": 0.1,
                "share_of_spend": 0.4132,
            },
            200,
            False,
        ),
        EvidenceRecord(
            "ev-trait",
            EvidenceKind.TRAIT,
            "Bought in 3 or more categories",
            {
                "share_valuable": 0.62,
                "share_all": 0.18,
                "lift": 3.444,
                "n_valuable": 124,
                "n_all": 360,
            },
            124,
            False,
        ),
        EvidenceRecord(
            "ev-small", EvidenceKind.TRAIT, "Placed most orders by phone", {}, None, True
        ),
        EvidenceRecord(
            "ev-holdout",
            EvidenceKind.HOLDOUT,
            "Profile tested on the following 180 days",
            {
                "lift": 2.71,
                "threshold": 1.5,
                "matched_customers": 240,
                "outcome_rate_matched": 0.271,
                "outcome_rate_all": 0.1,
            },
            240,
            False,
        ),
    ]
    return {record.id: record for record in records}
