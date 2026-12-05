import asyncio
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Query
from fastapi.responses import FileResponse

from app.api.dependencies import DatasetsDep
from app.schemas.datasets import (
    DatasetManifest,
    DatasetRecordOut,
    DatasetRequest,
    DatasetSummary,
    DocumentDatasetRequest,
    ExportFormat,
    Split,
)

router = APIRouter(prefix="/datasets", tags=["datasets"])
MEDIA = {"csv": "text/csv", "json": "application/json", "jsonl": "application/x-ndjson",
         "parquet": "application/vnd.apache.parquet"}  # fmt: skip


@router.post("", status_code=201)
async def create_dataset(
    service: DatasetsDep, body: Annotated[DatasetRequest, Body()]
) -> DatasetManifest:
    """Documental desde Silver, o de instrucciones/conversaciones con ejemplos revisados."""
    return await asyncio.to_thread(service.create, body)


@router.post("/preview")
async def preview_dataset(service: DatasetsDep, body: DocumentDatasetRequest) -> dict:
    return await asyncio.to_thread(service.preview, body)


@router.get("")
async def list_datasets(service: DatasetsDep) -> list[DatasetSummary]:
    return await asyncio.to_thread(service.store.list)


@router.get("/{dataset_id}")
async def get_dataset(dataset_id: UUID, service: DatasetsDep) -> DatasetManifest:
    return await asyncio.to_thread(service.store.get, dataset_id)


@router.get("/{dataset_id}/records")
async def dataset_records(
    dataset_id: UUID,
    service: DatasetsDep,
    split: Split | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[DatasetRecordOut]:
    records = await asyncio.to_thread(service.store.records, dataset_id, split)
    return records[offset : offset + limit]


@router.get("/{dataset_id}/export")
async def export_dataset(
    dataset_id: UUID, service: DatasetsDep, format: ExportFormat = "jsonl",
    split: Split | None = None,
) -> FileResponse:  # fmt: skip
    manifest = await asyncio.to_thread(service.store.get, dataset_id)
    path = await asyncio.to_thread(service.store.export, dataset_id, format, split)
    name = f"{manifest.name}-v{manifest.version}-{split or 'all'}.{format}"
    return FileResponse(path, media_type=MEDIA[format], filename=name)
