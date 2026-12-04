import asyncio

from fastapi import APIRouter

from app.api.dependencies import BronzeDep, CatalogDep, ContextDep, GoldDep, PipelineDep, ScraperDep
from app.api.routes.search import extract_and_process
from app.core.exceptions import DatabaseError
from app.schemas.context import ContextRequest, ContextResponse

router = APIRouter(tags=["context"])


@router.post("/optimize-context")
async def optimize_context(
    body: ContextRequest,
    service: ContextDep,
    scraper: ScraperDep,
    bronze: BronzeDep,
    pipeline: PipelineDep,
    catalog: CatalogDep,
    gold: GoldDep,
) -> ContextResponse:
    """Selecciona fragmentos para `query` sin superar `budget_tokens`."""
    if body.url is not None:
        silver_id = await extract_and_process(body.url, scraper, bronze, pipeline, catalog)
        body = body.model_copy(update={"silver_ids": [silver_id]})

    def run() -> ContextResponse:
        response = service.build(body)
        if body.store:
            record = gold.save_result(body, response, response.considered)
            response.gold_id = record.id
            if catalog is not None:
                try:
                    catalog.record_gold(record)
                except DatabaseError as exc:
                    response.storage_warnings.append(exc.code)
        return response

    return await asyncio.to_thread(run)
