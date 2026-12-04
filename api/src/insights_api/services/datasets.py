"""Uploading purchase history through the privacy gate, and reading datasets back."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import Any
from uuid import UUID

import anyio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from insights_api.auth import Principal
from insights_api.contracts import GateReport, IngestResult, Provenance, Tier, TransactionRow
from insights_api.db import Database
from insights_api.errors import NotFoundError
from insights_api.ingest import inspect_csv
from insights_api.models import Dataset
from insights_api.schemas import DatasetOut
from insights_api.services import audit
from insights_api.services.evidence import provenance_out

GATE_PROVENANCE = Provenance(
    Tier.COMPUTED,
    "privacy_gate",
    "Column allow-list and pattern checks on every row; reports counts, never values.",
)

# One INSERT ... SELECT FROM unnest(...) per chunk: a handful of round trips
# for a large file instead of one per row. (COPY is not allowed on tables with
# row-level security.)
_INSERT_CHUNK = 20_000
_INSERT_TRANSACTIONS = text(
    """
    INSERT INTO transactions
        (tenant_id, dataset_id, customer_ref, occurred_at, amount_cents, category, channel)
    SELECT CAST(:tenant_id AS uuid), CAST(:dataset_id AS uuid), r.*
    FROM unnest(
        CAST(:refs AS text[]),
        CAST(:occurred AS timestamptz[]),
        CAST(:amounts AS bigint[]),
        CAST(:categories AS text[]),
        CAST(:channels AS text[])
    ) AS r
    """
)


def _gate_report_json(report: GateReport) -> dict[str, Any]:
    return {
        "accepted": report.accepted,
        "row_count": report.row_count,
        "columns": list(report.columns),
        "checks": [
            {
                "code": c.code,
                "severity": c.severity.value,
                "column": c.column,
                "message": c.message,
                "sample_count": c.sample_count,
            }
            for c in report.checks
        ],
    }


def dataset_out(row: Dataset) -> DatasetOut:
    gate = {**row.gate_report, "provenance": provenance_out(GATE_PROVENANCE)}
    return DatasetOut.model_validate(
        {
            "id": row.id,
            "name": row.name,
            "status": row.status,
            "row_count": row.row_count,
            "customer_count": row.customer_count,
            "period_start": row.period_start,
            "period_end": row.period_end,
            "sha256": row.sha256,
            "uploaded_by": row.uploaded_by,
            "created_at": row.created_at,
            "gate_report": gate,
        }
    )


@dataclass(frozen=True, slots=True)
class _Inspected:
    result: IngestResult
    rows: tuple[TransactionRow, ...]
    customer_count: int
    period_start: datetime | None
    period_end: datetime | None
    sha256: str


def _inspect(data: bytes) -> _Inspected:
    """Everything CPU-bound about an upload, so it can run in a worker thread."""
    result = inspect_csv(data)
    rows = result.rows if result.report.accepted else ()
    return _Inspected(
        result=result,
        rows=rows,
        customer_count=len({r.customer_ref for r in rows}),
        period_start=min((r.occurred_at for r in rows), default=None),
        period_end=max((r.occurred_at for r in rows), default=None),
        sha256=hashlib.sha256(data).hexdigest(),
    )


async def _insert_transactions(
    session: AsyncSession, tenant_id: UUID, dataset_id: UUID, rows: Sequence[TransactionRow]
) -> None:
    for start in range(0, len(rows), _INSERT_CHUNK):
        chunk = rows[start : start + _INSERT_CHUNK]
        await session.execute(
            _INSERT_TRANSACTIONS,
            {
                "tenant_id": str(tenant_id),
                "dataset_id": str(dataset_id),
                "refs": [r.customer_ref for r in chunk],
                "occurred": [r.occurred_at for r in chunk],
                "amounts": [r.amount_cents for r in chunk],
                "categories": [r.category for r in chunk],
                "channels": [r.channel for r in chunk],
            },
        )


async def upload_dataset(
    database: Database, principal: Principal, *, name: str, data: bytes
) -> DatasetOut:
    """Run the gate off the event loop, then store the verdict (and rows, if accepted).

    A rejected file is still recorded, with its gate report and no rows, so
    the attempt is visible and audited.
    """
    inspected = await anyio.to_thread.run_sync(partial(_inspect, data))
    result, rows = inspected.result, inspected.rows
    tenant_id = principal.tenant_id
    dataset = Dataset(
        tenant_id=tenant_id,
        id=uuid.uuid4(),
        name=name,
        status="accepted" if result.report.accepted else "rejected",
        row_count=len(rows),
        customer_count=inspected.customer_count,
        period_start=inspected.period_start,
        period_end=inspected.period_end,
        sha256=inspected.sha256,
        uploaded_by=principal.sub,
        created_at=datetime.now(UTC),
        gate_report=_gate_report_json(result.report),
    )

    async with database.tenant_session(tenant_id) as session:
        session.add(dataset)
        await session.flush()
        await _insert_transactions(session, tenant_id, dataset.id, rows)
        await audit.append(
            session,
            tenant_id=tenant_id,
            actor=principal.sub,
            action=f"dataset.{dataset.status}",
            resource=f"dataset:{dataset.id}",
            detail={
                "name": name,
                "row_count": dataset.row_count,
                "sha256": dataset.sha256,
                "check_codes": sorted({c.code for c in result.report.checks}),
            },
        )
    return dataset_out(dataset)


async def list_datasets(session: AsyncSession, tenant_id: UUID) -> list[DatasetOut]:
    rows = await session.scalars(
        select(Dataset)
        .where(Dataset.tenant_id == tenant_id)
        .order_by(Dataset.created_at.desc(), Dataset.id)
    )
    return [dataset_out(row) for row in rows]


async def get_dataset_row(session: AsyncSession, tenant_id: UUID, dataset_id: UUID) -> Dataset:
    row: Dataset | None = await session.scalar(
        select(Dataset).where(Dataset.tenant_id == tenant_id, Dataset.id == dataset_id)
    )
    if row is None:
        raise NotFoundError("Dataset not found.")
    return row


async def find_dataset_by_name(session: AsyncSession, tenant_id: UUID, name: str) -> Dataset | None:
    row: Dataset | None = await session.scalar(
        select(Dataset)
        .where(Dataset.tenant_id == tenant_id, Dataset.name == name)
        .order_by(Dataset.created_at.desc())
        .limit(1)
    )
    return row
