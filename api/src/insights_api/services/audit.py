"""The append-only, hash-chained audit log.

Each tenant has its own chain: ``hash = sha256(prev_hash || canonical_json(entry))``
with the first entry chained to 64 zeros. Appends take a transaction-scoped
advisory lock per tenant, so two concurrent requests cannot both read the same
tail and fork the chain. An entry is written in the same transaction as the
change it records, so the log never claims something that was rolled back.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from insights_api.models import AuditEntry

GENESIS_HASH = "0" * 64
_VERIFY_BATCH = 1000

_LOCK_TENANT_CHAIN = text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))")


def canonical_json(value: Mapping[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def entry_hash(
    *,
    prev_hash: str,
    tenant_id: UUID,
    seq: int,
    at: datetime,
    actor: str,
    action: str,
    resource: str,
    detail: Mapping[str, Any],
) -> str:
    payload = canonical_json(
        {
            "tenant_id": str(tenant_id),
            "seq": seq,
            "at": at.astimezone(UTC).isoformat(),
            "actor": actor,
            "action": action,
            "resource": resource,
            "detail": detail,
        }
    )
    return hashlib.sha256((prev_hash + payload).encode("utf-8")).hexdigest()


def _hash_of(entry: AuditEntry) -> str:
    return entry_hash(
        prev_hash=entry.prev_hash,
        tenant_id=entry.tenant_id,
        seq=entry.seq,
        at=entry.at,
        actor=entry.actor,
        action=entry.action,
        resource=entry.resource,
        detail=entry.detail,
    )


async def append(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor: str,
    action: str,
    resource: str,
    detail: Mapping[str, Any] | None = None,
) -> AuditEntry:
    """Append an entry inside the caller's (tenant-scoped) transaction."""
    await session.execute(_LOCK_TENANT_CHAIN, {"key": f"audit_log:{tenant_id}"})
    tail = (
        await session.execute(
            select(AuditEntry.seq, AuditEntry.hash)
            .where(AuditEntry.tenant_id == tenant_id)
            .order_by(AuditEntry.seq.desc())
            .limit(1)
        )
    ).first()
    seq, prev_hash = (tail[0] + 1, tail[1]) if tail else (1, GENESIS_HASH)

    entry = AuditEntry(
        tenant_id=tenant_id,
        seq=seq,
        at=datetime.now(UTC),
        actor=actor,
        action=action,
        resource=resource,
        detail=dict(detail or {}),
        prev_hash=prev_hash,
    )
    entry.hash = _hash_of(entry)
    session.add(entry)
    await session.flush()
    return entry


async def list_entries(
    session: AsyncSession, tenant_id: UUID, *, limit: int, offset: int
) -> tuple[list[AuditEntry], int]:
    total = await session.scalar(
        select(func.count()).select_from(AuditEntry).where(AuditEntry.tenant_id == tenant_id)
    )
    rows = await session.scalars(
        select(AuditEntry)
        .where(AuditEntry.tenant_id == tenant_id)
        .order_by(AuditEntry.seq.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows), int(total or 0)


@dataclass(frozen=True, slots=True)
class ChainVerification:
    valid: bool
    entries: int
    first_invalid_seq: int | None


async def verify_chain(session: AsyncSession, tenant_id: UUID) -> ChainVerification:
    """Recompute every hash in order; report the first entry that does not check out.

    An entry is invalid if its sequence number skips, its ``prev_hash`` is not
    the previous entry's hash, or its own hash does not match its contents.
    Reads in keyset-paginated batches so memory stays flat for long chains.
    """
    total = int(
        await session.scalar(
            select(func.count()).select_from(AuditEntry).where(AuditEntry.tenant_id == tenant_id)
        )
        or 0
    )
    expected_prev, expected_seq = GENESIS_HASH, 1
    while True:
        batch = list(
            await session.scalars(
                select(AuditEntry)
                .where(AuditEntry.tenant_id == tenant_id, AuditEntry.seq >= expected_seq)
                .order_by(AuditEntry.seq)
                .limit(_VERIFY_BATCH)
            )
        )
        for entry in batch:
            if (
                entry.seq != expected_seq
                or entry.prev_hash != expected_prev
                or entry.hash != _hash_of(entry)
            ):
                return ChainVerification(False, total, entry.seq)
            expected_prev, expected_seq = entry.hash, entry.seq + 1
        if len(batch) < _VERIFY_BATCH:
            return ChainVerification(True, total, None)
