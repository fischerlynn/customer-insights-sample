"""Exporting a stored dataset as the CSV the upload accepts."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC
from functools import partial
from uuid import UUID

import anyio
from sqlalchemy import select

from insights_api.auth import Principal
from insights_api.contracts import TransactionRow
from insights_api.db import Database
from insights_api.errors import ConflictError
from insights_api.models import Transaction
from insights_api.services import audit
from insights_api.services.datasets import get_dataset_row
from insights_api.synth import to_csv

_UNSAFE_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")
_MAX_STEM = 80


@dataclass(frozen=True, slots=True)
class DatasetExport:
    filename: str
    rows: int
    content: bytes


def safe_filename(name: str, dataset_id: UUID) -> str:
    """An ASCII-only ``.csv`` file name: no quotes, slashes or control characters."""
    stem = _UNSAFE_FILENAME.sub("-", name).strip("-.")[:_MAX_STEM].strip("-.")
    return f"{stem or f'dataset-{dataset_id}'}.csv"


async def export_dataset(
    database: Database, principal: Principal, dataset_id: UUID
) -> DatasetExport:
    """Read the dataset's stored rows and audit the export in the same transaction."""
    tenant_id = principal.tenant_id
    async with database.tenant_session(tenant_id) as session:
        dataset = await get_dataset_row(session, tenant_id, dataset_id)
        if dataset.status != "accepted":
            raise ConflictError("A rejected dataset has no stored rows to export.")
        result = await session.execute(
            select(
                Transaction.customer_ref,
                Transaction.occurred_at,
                Transaction.amount_cents,
                Transaction.category,
                Transaction.channel,
            )
            .where(Transaction.tenant_id == tenant_id, Transaction.dataset_id == dataset_id)
            .order_by(
                Transaction.customer_ref.collate("C"), Transaction.occurred_at, Transaction.id
            )
        )
        rows = [
            TransactionRow(
                customer_ref=ref,
                occurred_at=occurred.astimezone(UTC),
                amount_cents=amount,
                category=category,
                channel=channel,
            )
            for ref, occurred, amount, category, channel in result
        ]
        await audit.append(
            session,
            tenant_id=tenant_id,
            actor=principal.sub,
            action="dataset.exported",
            resource=f"dataset:{dataset_id}",
            detail={"dataset_id": str(dataset_id), "rows": len(rows)},
        )
        filename = safe_filename(dataset.name, dataset_id)
    content = await anyio.to_thread.run_sync(partial(to_csv, rows))
    return DatasetExport(filename=filename, rows=len(rows), content=content)
