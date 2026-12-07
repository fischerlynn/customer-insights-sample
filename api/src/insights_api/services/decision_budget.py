"""The per-tenant daily allowance of decision-model calls.

Usage is read from the audit log, not from builds or profiles: each
``profile.built`` entry records ``detail.decision_calls``, and so does each
``profile.build_failed`` entry (a build that spent calls and then failed). The
log is append-only, so resetting a workspace cannot clear the day's count. A
day is a UTC calendar day.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import Numeric, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insights_api.contracts import EvidenceRecord
from insights_api.errors import AppError
from insights_api.models import AuditEntry
from insights_api.narrative.validator import MAX_CLAIMS

BUILT_ACTION = "profile.built"
FAILED_ACTION = "profile.build_failed"
REFUSED_ACTION = "profile.build_refused"
COUNTED_ACTIONS = (BUILT_ACTION, FAILED_ACTION)


class DecisionAllowanceExceeded(AppError):
    """The build could need more decision-model calls than the tenant has left today."""

    status = 429


@dataclass(frozen=True, slots=True)
class AllowanceCheck:
    """The numbers behind an allow-or-refuse decision for one build."""

    needed: int
    used: int
    limit: int
    remaining: int | None
    resets_at: datetime
    subject: str = "build"

    @property
    def allowed(self) -> bool:
        return self.remaining is None or self.needed <= self.remaining

    def detail(self) -> dict[str, Any]:
        return {
            "estimated_calls": self.needed,
            "used_today": self.used,
            "remaining_today": self.remaining,
            "daily_limit": self.limit,
            "resets_at": self.resets_at.isoformat(),
        }

    def refusal(self, now: datetime | None = None) -> DecisionAllowanceExceeded:
        moment = (now or datetime.now(UTC)).astimezone(UTC)
        retry_after = max(1, math.ceil((self.resets_at - moment).total_seconds()))
        return DecisionAllowanceExceeded(self.message(), headers={"Retry-After": str(retry_after)})

    def message(self) -> str:
        return (
            f"Daily decision-model limit reached: this {self.subject} could need up to "
            f"{self.needed} calls, but only {self.remaining} of {self.limit} remain today "
            f"({self.used} used). The allowance resets at 00:00 UTC."
        )


def utc_day_bounds(now: datetime | None = None) -> tuple[datetime, datetime]:
    """The start (inclusive) and end (exclusive) of the UTC day containing ``now``."""
    moment = (now or datetime.now(UTC)).astimezone(UTC)
    start = datetime(moment.year, moment.month, moment.day, tzinfo=UTC)
    return start, start + timedelta(days=1)


async def decision_calls_today(
    session: AsyncSession, tenant_id: UUID, *, now: datetime | None = None
) -> int:
    """Sum of ``detail.decision_calls`` over the tenant's counted audit entries today (UTC)."""
    start, end = utc_day_bounds(now)
    calls = func.jsonb_extract_path(AuditEntry.detail, "decision_calls")
    calls_text = func.jsonb_extract_path_text(AuditEntry.detail, "decision_calls")
    total = await session.scalar(
        select(func.coalesce(func.sum(cast(calls_text, Numeric)), 0)).where(
            AuditEntry.tenant_id == tenant_id,
            AuditEntry.action.in_(COUNTED_ACTIONS),
            AuditEntry.at >= start,
            AuditEntry.at < end,
            func.jsonb_typeof(calls) == "number",
        )
    )
    return int(total or 0)


def remaining_from(used: int, limit: int) -> int | None:
    """Calls left out of ``limit``; ``None`` when ``limit`` is 0 (unlimited)."""
    if limit <= 0:
        return None
    return max(0, limit - used)


async def remaining_allowance(
    session: AsyncSession, tenant_id: UUID, *, limit: int, now: datetime | None = None
) -> int | None:
    """Decision calls the tenant may still make today; ``None`` means unlimited."""
    if limit <= 0:
        return None
    return remaining_from(await decision_calls_today(session, tenant_id, now=now), limit)


def worst_case_calls(evidence: Sequence[EvidenceRecord]) -> int:
    """At most one decision call per summary sentence; none when nothing can be cited."""
    return MAX_CLAIMS if any(not record.suppressed for record in evidence) else 0


async def check_allowance(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    needed: int,
    limit: int,
    now: datetime | None = None,
    subject: str = "build",
) -> AllowanceCheck:
    """Whether ``needed`` more calls fit in today's allowance (``limit`` 0 means unlimited)."""
    _, resets_at = utc_day_bounds(now)
    used = 0 if limit <= 0 else await decision_calls_today(session, tenant_id, now=now)
    return AllowanceCheck(
        needed=needed,
        used=used,
        limit=limit,
        remaining=remaining_from(used, limit),
        resets_at=resets_at,
        subject=subject,
    )
