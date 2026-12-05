import asyncio
from uuid import UUID

from fastapi import APIRouter

from app.api.dependencies import (
    BronzeDep,
    CatalogDep,
    LLMDep,
    PipelineDep,
    ScraperDep,
    SearchDep,
)
from app.core.exceptions import ScrapeFailedError
from app.medallion.pipeline import store_bronze
from app.schemas.search import SearchRequest, SearchResponse
from app.schemas.silver import CleaningRules

router = APIRouter(tags=["search"])


async def extract_and_process(url, scraper, bronze, pipeline, catalog) -> UUID:
    """Extraer -> Bronze -> Silver. Devuelve el documento Silver."""
    result = await store_bronze(bronze, await scraper.scrape(url), catalog)
    if result.bronze_id is None:
        code = result.error.code if result.error else "storage_error"
        raise ScrapeFailedError(f"No se pudo extraer la pagina ({code})")
    document = await asyncio.to_thread(pipeline.process, result.bronze_id, CleaningRules())
    return document.id


@router.post("/search")
async def search(
    body: SearchRequest,
    service: SearchDep,
    scraper: ScraperDep,
    bronze: BronzeDep,
    pipeline: PipelineDep,
    catalog: CatalogDep,
    llm: LLMDep,
) -> SearchResponse:
    """Con `url`: extraer -> Bronze -> Silver -> fragmentos -> orden por relevancia."""
    if body.url is not None:
        silver_id = await extract_and_process(body.url, scraper, bronze, pipeline, catalog)
        body = body.model_copy(update={"silver_ids": [silver_id]})
    if body.rewrite:
        return await asyncio.to_thread(llm.search, body)
    return await asyncio.to_thread(service.search, body)
