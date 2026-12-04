import asyncio
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.dependencies import CatalogDep, PipelineDep, SilverDep
from app.core.exceptions import EngineError
from app.medallion.silver import summarize
from app.schemas.silver import (
    ProcessBatchItem,
    ProcessBatchRequest,
    ProcessRequest,
    SilverDocument,
    SilverPage,
)

router = APIRouter(tags=["silver"])


# "batch" se declara antes para que no se interprete como identificador.
@router.post("/process/batch")
async def process_batch(body: ProcessBatchRequest, pipeline: PipelineDep) -> list[ProcessBatchItem]:
    """Un documento fallido no detiene a los demas."""

    def run() -> list[ProcessBatchItem]:
        items = []
        for document_id in body.document_ids:
            try:
                silver = summarize(pipeline.process(document_id, body.rules))
                items.append(ProcessBatchItem(bronze_document_id=document_id, silver=silver))
            except EngineError as exc:
                items.append(ProcessBatchItem(bronze_document_id=document_id, error=exc.code))
        return items

    return await asyncio.to_thread(run)


@router.post("/process/{document_id}")
async def process(
    document_id: UUID, pipeline: PipelineDep, body: ProcessRequest | None = None
) -> SilverDocument:
    rules = (body or ProcessRequest()).rules
    return await asyncio.to_thread(pipeline.process, document_id, rules)


@router.get("/silver")
async def list_silver(
    store: SilverDep,
    catalog: CatalogDep,
    bronze_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SilverPage:
    if catalog is not None:
        return await asyncio.to_thread(catalog.list_silver, limit, offset, bronze_id)
    return await asyncio.to_thread(store.list, limit, offset, bronze_id)


@router.get("/silver/{document_id}")
async def get_silver_document(document_id: UUID, store: SilverDep) -> SilverDocument:
    return await asyncio.to_thread(store.get, document_id)
