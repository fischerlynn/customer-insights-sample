"""The default decision model: no model at all.

It answers "is this sentence supported?" with the same arithmetic the
validator already runs (it cites evidence, and its numbers match), so a
deployment without any external service still has a complete pipeline, and
the UI can say honestly that no model was consulted.
"""

from __future__ import annotations

from collections.abc import Sequence

from insights_api.contracts import EvidenceRecord, Judgement, Tier
from insights_api.narrative.numbers import unmatched_numbers


class DeterministicDecisionModel:
    name = "deterministic"
    tier = Tier.COMPUTED

    async def is_supported(self, claim: str, evidence: Sequence[EvidenceRecord]) -> Judgement:
        usable = [r for r in evidence if not r.suppressed]
        if not usable:
            return self._judge(False, "No model consulted: the sentence cites no usable evidence.")
        missing = unmatched_numbers(claim, usable)
        if missing:
            return self._judge(
                False, f"No model consulted: {len(missing)} number(s) do not match the evidence."
            )
        return self._judge(
            True, "No model consulted: the sentence cites evidence and its numbers match."
        )

    def _judge(self, supported: bool, detail: str) -> Judgement:
        return Judgement(
            supported=supported,
            score=1.0 if supported else 0.0,
            confidence=None,
            provider=self.name,
            model=None,
            detail=detail,
        )
