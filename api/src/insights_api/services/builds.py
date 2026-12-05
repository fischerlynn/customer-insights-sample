"""The build record: one row per profile build and its append-only stage log.

A build is recorded so it can be followed while it runs and read afterwards:

* the ``builds`` row is inserted and committed before any work starts;
* each stage is appended, in its own short committed transaction, as soon as
  its result exists, with counts only (never row values or customer refs);
* the row is then marked succeeded or failed.

The live stream (:func:`build_events`) polls these stored rows, each poll in
its own short tenant session, so it only ever shows what is stored.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

import anyio
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from insights_api.auth import Principal
from insights_api.contracts import (
    DecisionModel,
    EvidenceRecord,
    Judgement,
    SentenceReport,
    Tier,
    ValidatedNarrative,
    ValidationStatus,
)
from insights_api.db import Database
from insights_api.errors import AppError, ConflictError, NotFoundError
from insights_api.models import Build, BuildStage
from insights_api.schemas import BuildDoneEvent, BuildOut, BuildStageOut, StageName
from insights_api.services.datasets import get_dataset_row

StageStatus = Literal["ok", "failed", "skipped"]

# The live stream's timings (seconds). Module attributes so tests can shorten them.
STREAM_WAIT_FOR_BUILD_SECONDS = 30.0
STREAM_MAX_SECONDS = 180.0
STREAM_HEARTBEAT_SECONDS = 15.0
STREAM_POLL_SECONDS = 0.5

MAX_ERROR_CHARS = 300


def short_error(exc: BaseException) -> str:
    """A one-line reason for a failed build: a domain error's detail, else the type only."""
    if isinstance(exc, AppError):
        text = exc.detail
    else:
        text = f"The build failed unexpectedly ({type(exc).__name__})."
    first_line = text.strip().splitlines()[0] if text.strip() else "The build failed."
    return first_line[:MAX_ERROR_CHARS]


# --- counting decision-model calls ----------------------------------------------


class CountingDecisionModel:
    """Wraps a decision model and counts the calls that reach a real model.

    Only a model of the decision tier is counted: the arithmetic fallback
    ("deterministic") consults no model, so it uses none of the allowance.
    """

    def __init__(self, inner: DecisionModel) -> None:
        self._inner = inner
        self.name = inner.name
        self.tier = inner.tier
        self.calls = 0

    async def is_supported(self, claim: str, evidence: Sequence[EvidenceRecord]) -> Judgement:
        if self.tier is Tier.DECISION:
            self.calls += 1
        return await self._inner.is_supported(claim, evidence)


# --- recording ------------------------------------------------------------------


@dataclass
class BuildRecorder:
    """Appends the stages of one build, each in its own committed tenant transaction."""

    database: Database
    tenant_id: UUID
    build_id: UUID
    next_seq: int = 0
    current: StageName = "dataset"
    finished: bool = False

    async def stage(
        self,
        stage: StageName,
        summary: str,
        counts: Mapping[str, Any],
        detail: Mapping[str, Any] | None = None,
        *,
        status: StageStatus = "ok",
    ) -> None:
        row = BuildStage(
            tenant_id=self.tenant_id,
            build_id=self.build_id,
            seq=self.next_seq,
            at=datetime.now(UTC),
            stage=stage,
            status=status,
            summary=summary,
            counts=_json_safe(counts),
            detail=_json_safe(detail or {}),
        )
        async with self.database.tenant_session(self.tenant_id) as session:
            session.add(row)
        self.next_seq += 1

    async def succeed(self, profile_id: UUID, decision_calls: int) -> None:
        await self._finish("succeeded", profile_id=profile_id, decision_calls=decision_calls)

    async def fail(self, exc: BaseException, decision_calls: int) -> None:
        """Record the current stage as failed and end the build failed. Never raises."""
        if self.finished:
            return
        error = short_error(exc)
        try:
            await self.stage(self.current, error, {}, status="failed")
            await self._finish("failed", error=error, decision_calls=decision_calls)
        except Exception:  # noqa: S110 - the original error is the one worth raising
            pass

    async def _finish(
        self,
        status: Literal["succeeded", "failed"],
        *,
        profile_id: UUID | None = None,
        error: str | None = None,
        decision_calls: int = 0,
    ) -> None:
        async with self.database.tenant_session(self.tenant_id) as session:
            build = await session.get(Build, (self.tenant_id, self.build_id))
            if build is None:  # deleted while running (a workspace reset); nothing to mark
                return
            build.status = status
            build.finished_at = datetime.now(UTC)
            build.profile_id = profile_id
            build.error = error
            build.decision_calls = decision_calls
        self.finished = True


async def start_build(
    database: Database, principal: Principal, dataset_id: UUID, build_id: UUID
) -> BuildRecorder:
    """Insert and commit the ``builds`` row before any work starts.

    404 when the dataset is not in the tenant; 409 when the tenant already has
    a build with this id (a client may supply its own id, but only once).
    """
    tenant_id = principal.tenant_id
    try:
        async with database.tenant_session(tenant_id) as session:
            await get_dataset_row(session, tenant_id, dataset_id)
            if await session.get(Build, (tenant_id, build_id)) is not None:
                raise ConflictError("A build with this id already exists.")
            session.add(
                Build(
                    tenant_id=tenant_id,
                    id=build_id,
                    dataset_id=dataset_id,
                    profile_id=None,
                    status="running",
                    started_at=datetime.now(UTC),
                    started_by=principal.sub,
                    error=None,
                    decision_calls=0,
                )
            )
    except IntegrityError as exc:  # a concurrent request inserted the same id first
        raise ConflictError("A build with this id already exists.") from exc
    return BuildRecorder(database, tenant_id, build_id)


# --- what each stage records ------------------------------------------------------


def gate_counts(gate_report: Mapping[str, Any]) -> dict[str, int | bool]:
    """Counts from the dataset's stored privacy-gate report (no messages, no values)."""
    checks = gate_report.get("checks") or []
    severities = [c.get("severity") for c in checks if isinstance(c, Mapping)]
    return {
        "gate_accepted": bool(gate_report.get("accepted", False)),
        "gate_rows_checked": int(gate_report.get("row_count", 0) or 0),
        "gate_findings": len(severities),
        "gate_errors": sum(1 for s in severities if s == "error"),
        "gate_warnings": sum(1 for s in severities if s == "warning"),
    }


def sentence_json(report: SentenceReport) -> dict[str, Any]:
    return {
        "text": report.text,
        "evidence_ids": list(report.evidence_ids),
        "checks": [{"name": c.name, "passed": c.passed, "detail": c.detail} for c in report.checks],
        "decision_score": report.decision_score,
    }


def narrative_stage(
    narrative: ValidatedNarrative, decision_calls: int
) -> tuple[str, dict[str, Any], dict[str, Any], StageStatus]:
    """Summary, counts, detail and status of the ``narrative`` stage."""
    sentences = [sentence_json(s) for s in narrative.sentences]
    passed = sum(1 for s in narrative.sentences if all(c.passed for c in s.checks))
    counts = {
        "sentences": len(sentences),
        "sentences_passed": passed,
        "decision_calls": decision_calls,
    }
    detail = {
        "provider": narrative.provider,
        "source": narrative.source.value,
        "validation_status": narrative.status.value,
        "reasons": list(narrative.reasons),
        "sentences": sentences,
    }
    status: StageStatus = "ok"
    if narrative.status is ValidationStatus.PASSED:
        summary = f"{len(sentences)} sentences from {narrative.provider} passed every check."
    elif narrative.status is ValidationStatus.REJECTED:
        summary = f"Text from {narrative.provider} was rejected; the fixed template is shown."
    else:
        summary = "No citable evidence, so no summary was written."
        status = "skipped"
    return summary, counts, detail, status


def _json_safe(value: Mapping[str, Any]) -> dict[str, Any]:
    """Round-trip through JSON so datetimes and UUIDs are stored as strings."""
    result: dict[str, Any] = json.loads(json.dumps(dict(value), default=_default))
    return result


def _default(value: object) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    raise TypeError(f"not JSON serialisable: {type(value).__name__}")


# --- reading --------------------------------------------------------------------


def stage_out(row: BuildStage) -> BuildStageOut:
    return BuildStageOut.model_validate(
        {
            "seq": row.seq,
            "at": row.at,
            "stage": row.stage,
            "status": row.status,
            "summary": row.summary,
            "counts": row.counts,
            "detail": row.detail,
        }
    )


async def _build_row(session: AsyncSession, tenant_id: UUID, build_id: UUID) -> Build | None:
    build: Build | None = await session.scalar(
        select(Build).where(Build.tenant_id == tenant_id, Build.id == build_id)
    )
    return build


async def _stages_from(
    session: AsyncSession, tenant_id: UUID, build_id: UUID, seq: int
) -> list[BuildStage]:
    rows = await session.scalars(
        select(BuildStage)
        .where(
            BuildStage.tenant_id == tenant_id,
            BuildStage.build_id == build_id,
            BuildStage.seq >= seq,
        )
        .order_by(BuildStage.seq)
    )
    return list(rows)


async def get_build(session: AsyncSession, tenant_id: UUID, build_id: UUID) -> BuildOut:
    build = await _build_row(session, tenant_id, build_id)
    if build is None:
        raise NotFoundError("Build not found.")
    stages = await _stages_from(session, tenant_id, build_id, 0)
    return BuildOut.model_validate(
        {
            "id": build.id,
            "dataset_id": build.dataset_id,
            "profile_id": build.profile_id,
            "status": build.status,
            "started_at": build.started_at,
            "finished_at": build.finished_at,
            "started_by": build.started_by,
            "error": build.error,
            "decision_calls": build.decision_calls,
            "stages": [stage_out(s) for s in stages],
        }
    )


# --- the live stream ------------------------------------------------------------


async def wait_for_build(database: Database, tenant_id: UUID, build_id: UUID) -> bool:
    """Poll for the build row (the client subscribes before it posts). False if it never shows."""
    deadline = time.monotonic() + STREAM_WAIT_FOR_BUILD_SECONDS
    while True:
        async with database.tenant_session(tenant_id) as session:
            if await _build_row(session, tenant_id, build_id) is not None:
                return True
        if time.monotonic() >= deadline:
            return False
        await anyio.sleep(STREAM_POLL_SECONDS)


def sse(event: str, data: str) -> str:
    return f"event: {event}\ndata: {data}\n\n"


async def build_events(database: Database, tenant_id: UUID, build_id: UUID) -> AsyncIterator[str]:
    """Every stored stage from seq 0, then ``done``; a ``: ping`` comment between quiet spells.

    Each poll reads the build row before the stages: a build is marked finished
    only after its last stage commits, so once the row says finished, that read
    of the stages holds every stage.
    """
    started = last_sent = time.monotonic()
    next_seq = 0
    while True:
        async with database.tenant_session(tenant_id) as session:
            build = await _build_row(session, tenant_id, build_id)
            stages = await _stages_from(session, tenant_id, build_id, next_seq)
            done = (
                None
                if build is None or build.status == "running"
                else BuildDoneEvent.model_validate(
                    {"status": build.status, "profile_id": build.profile_id, "error": build.error}
                )
            )
        for row in stages:
            yield sse("stage", stage_out(row).model_dump_json())
            next_seq = row.seq + 1
            last_sent = time.monotonic()
        if done is not None:
            yield sse("done", done.model_dump_json())
            return
        if build is None:  # deleted mid-stream: nothing more will ever be stored
            gone = BuildDoneEvent(status="failed", profile_id=None, error="The build was removed.")
            yield sse("done", gone.model_dump_json())
            return
        now = time.monotonic()
        if now - started >= STREAM_MAX_SECONDS:
            return
        if now - last_sent >= STREAM_HEARTBEAT_SECONDS:
            yield ": ping\n\n"
            last_sent = now
        await anyio.sleep(STREAM_POLL_SECONDS)
