"""One live call to TypeSafe's Jev. Skipped unless ``JEV_API_KEY`` is set; never prints the key."""

from __future__ import annotations

import os

import pytest

from insights_api.contracts import EvidenceKind, EvidenceRecord
from insights_api.decisions import JevDecisionModel

pytestmark = pytest.mark.live

RECORD = EvidenceRecord(
    "ev-live",
    EvidenceKind.TRAIT,
    "Bought in 3 or more categories",
    {"share_valuable": 0.62, "share_all": 0.18, "lift": 3.44, "n_valuable": 124, "n_all": 360},
    124,
    False,
)


@pytest.mark.skipif(not os.environ.get("JEV_API_KEY"), reason="JEV_API_KEY is not set")
async def test_jev_live_supported_and_unsupported() -> None:
    model = JevDecisionModel(
        api_key=os.environ["JEV_API_KEY"],
        base_url=os.environ.get("JEV_BASE_URL") or "https://api.typesafe.ai",
        model=os.environ.get("JEV_MODEL") or "jev-latest",
        timeout=20.0,
    )
    supported = await model.is_supported(
        "62% of the most valuable customers bought in 3 or more categories, "
        "against 18% of all customers.",
        [RECORD],
    )
    unsupported = await model.is_supported(
        "95% of the most valuable customers live near the coast and prefer weekend deliveries.",
        [RECORD],
    )
    print(
        f"\nlive jev: supported={supported.score:.3f} "
        f"unsupported={unsupported.score:.3f} model={supported.model}"
    )
    assert supported.supported
    assert not unsupported.supported
