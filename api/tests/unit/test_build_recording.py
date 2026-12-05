"""Recording a build's stages, and the per-sentence report behind the narrative stage."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

from insights_api.contracts import (
    Claim,
    EvidenceRecord,
    Judgement,
    NarrativeContext,
    NarrativeDraft,
    Tier,
    ValidationStatus,
)
from insights_api.db import Database
from insights_api.decisions import DeterministicDecisionModel
from insights_api.errors import ConflictError
from insights_api.models import Build, BuildStage
from insights_api.narrative import write_validated_narrative
from insights_api.services.builds import (
    BuildRecorder,
    CountingDecisionModel,
    gate_counts,
    narrative_stage,
    short_error,
    sse,
)

TENANT = UUID("11111111-1111-4111-8111-111111111111")


@dataclass
class FakeSession:
    store: FakeStore

    def add(self, row: object) -> None:
        self.store.pending.append(row)

    async def get(self, model: type[Build], key: tuple[UUID, UUID]) -> Build | None:
        return self.store.builds.get(key[1])


@dataclass
class FakeStore:
    """Stands in for ``Database``: counts transactions and keeps what each one committed."""

    builds: dict[UUID, Build] = field(default_factory=dict)
    committed: list[list[object]] = field(default_factory=list)
    pending: list[object] = field(default_factory=list)

    @asynccontextmanager
    async def tenant_session(self, tenant_id: UUID) -> AsyncIterator[FakeSession]:
        assert tenant_id == TENANT
        self.pending = []
        yield FakeSession(self)
        self.committed.append(self.pending)

    def stages(self) -> list[BuildStage]:
        return [row for batch in self.committed for row in batch if isinstance(row, BuildStage)]


def recorder_with_build() -> tuple[BuildRecorder, FakeStore]:
    store = FakeStore()
    build_id = uuid4()
    store.builds[build_id] = Build(
        tenant_id=TENANT,
        id=build_id,
        dataset_id=uuid4(),
        status="running",
        started_at=datetime.now(UTC),
        started_by="test",
        decision_calls=0,
    )
    return BuildRecorder(cast(Database, store), TENANT, build_id), store


async def test_each_stage_is_its_own_transaction_in_order() -> None:
    recorder, store = recorder_with_build()
    cutoff = datetime(2026, 1, 1, tzinfo=UTC)
    await recorder.stage("dataset", "read", {"rows": 10, "customers": 3})
    await recorder.stage("features", "profiled", {"cutoff": cutoff})

    assert [len(batch) for batch in store.committed] == [1, 1]
    first, second = store.stages()
    assert (first.seq, first.stage, first.status) == (0, "dataset", "ok")
    assert first.counts == {"rows": 10, "customers": 3}
    assert first.build_id == recorder.build_id and first.tenant_id == TENANT
    assert (second.seq, second.counts) == (1, {"cutoff": cutoff.isoformat()})


async def test_success_marks_the_build_with_profile_and_calls() -> None:
    recorder, store = recorder_with_build()
    profile_id = uuid4()
    await recorder.succeed(profile_id, decision_calls=4)
    build = store.builds[recorder.build_id]
    assert (build.status, build.profile_id, build.decision_calls) == ("succeeded", profile_id, 4)
    assert build.finished_at is not None and build.error is None


async def test_failure_records_the_current_stage_and_a_short_error() -> None:
    recorder, store = recorder_with_build()
    await recorder.stage("dataset", "read", {"rows": 1})
    recorder.current = "features"
    await recorder.fail(ValueError("secret detail\nTraceback (most recent call last)"), 0)

    failed = store.stages()[-1]
    assert (failed.seq, failed.stage, failed.status) == (1, "features", "failed")
    build = store.builds[recorder.build_id]
    assert build.status == "failed"
    assert build.error == "The build failed unexpectedly (ValueError)."
    assert "Traceback" not in failed.summary and "secret" not in failed.summary

    await recorder.fail(ValueError("again"), 0)  # a second call changes nothing
    assert len(store.stages()) == 2


def test_short_error_keeps_a_domain_detail_on_one_line() -> None:
    assert short_error(ConflictError("Only accepted.\nmore")) == "Only accepted."


def test_gate_counts_counts_findings_by_severity() -> None:
    report = {
        "accepted": True,
        "row_count": 120,
        "columns": ["customer_ref"],
        "checks": [
            {"code": "a", "severity": "warning", "message": "m", "sample_count": 2},
            {"code": "b", "severity": "warning", "message": "m", "sample_count": 1},
        ],
    }
    assert gate_counts(report) == {
        "gate_accepted": True,
        "gate_rows_checked": 120,
        "gate_findings": 2,
        "gate_errors": 0,
        "gate_warnings": 2,
    }


def test_sse_frames_an_event() -> None:
    assert sse("done", '{"a":1}') == 'event: done\ndata: {"a":1}\n\n'


# --- the narrative stage --------------------------------------------------------


class Scored:
    name = "scored"
    tier = Tier.DECISION

    def __init__(self, *scores: float) -> None:
        self.scores = list(scores)

    async def is_supported(self, claim: str, evidence: Sequence[EvidenceRecord]) -> Judgement:
        score = self.scores.pop(0)
        return Judgement(score >= 0.7, score, None, self.name, detail=f"score {score:.2f}")


class Fixed:
    name = "fixed"

    def __init__(self, *claims: Claim) -> None:
        self.claims = claims

    async def generate(self, context: NarrativeContext) -> NarrativeDraft:
        return NarrativeDraft(self.claims)


TRAIT_CLAIM = Claim("Valuable customers show a lift of 3.4.", ("ev-trait",))
COHORT_CLAIM = Claim("There are 200 valuable customers.", ("ev-cohort",))


async def narrate(
    evidence: dict[str, EvidenceRecord], decision: Any, *claims: Claim
) -> tuple[Any, CountingDecisionModel]:
    counting = CountingDecisionModel(decision)
    narrative = await write_validated_narrative(
        NarrativeContext(evidence=[r for r in evidence.values() if not r.suppressed]),
        provider=Fixed(*claims),
        decision_model=counting,
        allowed=evidence,
    )
    return narrative, counting


async def test_sentences_carry_four_checks_and_the_decision_score(
    evidence: dict[str, EvidenceRecord],
) -> None:
    narrative, counting = await narrate(evidence, Scored(0.91, 0.82), TRAIT_CLAIM, COHORT_CLAIM)
    assert narrative.status is ValidationStatus.PASSED
    summary, counts, detail, status = narrative_stage(narrative, counting.calls)

    assert status == "ok" and counts == {"sentences": 2, "sentences_passed": 2, "decision_calls": 2}
    first = detail["sentences"][0]
    assert first["text"] == TRAIT_CLAIM.text and first["evidence_ids"] == ["ev-trait"]
    assert [c["name"] for c in first["checks"]] == [
        "shape",
        "citations_exist",
        "numbers_match",
        "claims_supported",
    ]
    assert all(c["passed"] is True for c in first["checks"])
    assert [s["decision_score"] for s in detail["sentences"]] == [0.91, 0.82]
    assert "passed every check" in summary


async def test_a_rejected_draft_reports_which_check_failed_and_what_did_not_run(
    evidence: dict[str, EvidenceRecord],
) -> None:
    narrative, counting = await narrate(evidence, Scored(0.4, 0.99), TRAIT_CLAIM, COHORT_CLAIM)
    # The report does not change the verdict: the first unsupported sentence still rejects.
    assert narrative.status is ValidationStatus.REJECTED
    assert counting.calls == 1
    _, counts, detail, status = narrative_stage(narrative, counting.calls)
    assert status == "ok" and counts["sentences_passed"] == 0
    first, second = detail["sentences"]
    assert first["checks"][3]["passed"] is False and first["decision_score"] == 0.4
    assert second["checks"][3]["passed"] is None and second["decision_score"] is None
    assert detail["validation_status"] == "rejected" and detail["source"] == "template"


async def test_arithmetic_decisions_are_neither_scored_nor_counted(
    evidence: dict[str, EvidenceRecord],
) -> None:
    narrative, counting = await narrate(evidence, DeterministicDecisionModel(), COHORT_CLAIM)
    assert narrative.status is ValidationStatus.PASSED
    assert counting.calls == 0
    assert narrative.sentences[0].decision_score is None
    assert narrative.sentences[0].checks[3].passed is True
