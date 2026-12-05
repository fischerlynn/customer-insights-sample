"""Datasets: upload through the privacy gate, list, read."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, Response, UploadFile, status
from pydantic import StringConstraints

from insights_api.auth.dependencies import AdminPrincipal, CurrentPrincipal
from insights_api.errors import PayloadTooLargeError
from insights_api.routers.deps import State
from insights_api.schemas import DatasetList, DatasetOut
from insights_api.services import datasets, exports

router = APIRouter(prefix="/datasets", tags=["datasets"])

DatasetName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


@router.get("")
async def list_datasets(principal: CurrentPrincipal, state: State) -> DatasetList:
    async with state.database.tenant_session(principal.tenant_id) as session:
        items = await datasets.list_datasets(session, principal.tenant_id)
    return DatasetList(items=items)


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_dataset(
    principal: AdminPrincipal,
    state: State,
    file: Annotated[UploadFile, File(description="CSV with the allow-listed columns")],
    name: Annotated[DatasetName, Form()],
) -> DatasetOut:
    limit = state.settings.max_upload_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise PayloadTooLargeError(f"The file exceeds the limit of {limit} bytes.")
    return await datasets.upload_dataset(state.database, principal, name=name, data=data)


@router.get("/{dataset_id}")
async def get_dataset(dataset_id: UUID, principal: CurrentPrincipal, state: State) -> DatasetOut:
    async with state.database.tenant_session(principal.tenant_id) as session:
        row = await datasets.get_dataset_row(session, principal.tenant_id, dataset_id)
        return datasets.dataset_out(row)


@router.get(
    "/{dataset_id}/export",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
async def export_dataset(dataset_id: UUID, principal: AdminPrincipal, state: State) -> Response:
    exported = await exports.export_dataset(state.database, principal, dataset_id)
    return Response(
        content=exported.content,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{exported.filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
