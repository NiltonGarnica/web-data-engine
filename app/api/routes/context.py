import asyncio

from fastapi import APIRouter

from app.api.dependencies import BronzeDep, CatalogDep, ContextDep, PipelineDep, ScraperDep
from app.api.routes.search import extract_and_process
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
) -> ContextResponse:
    """Selecciona fragmentos para `query` sin superar `budget_tokens`."""
    if body.url is not None:
        silver_id = await extract_and_process(body.url, scraper, bronze, pipeline, catalog)
        body = body.model_copy(update={"silver_ids": [silver_id]})
    return await asyncio.to_thread(service.build, body)
