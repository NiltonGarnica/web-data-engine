import asyncio

from fastapi import APIRouter

from app.api.dependencies import BronzeDep, CatalogDep, PipelineDep, ScraperDep, SearchDep
from app.core.exceptions import ScrapeFailedError
from app.medallion.pipeline import store_bronze
from app.schemas.search import SearchRequest, SearchResponse
from app.schemas.silver import CleaningRules

router = APIRouter(tags=["search"])


@router.post("/search")
async def search(
    body: SearchRequest,
    service: SearchDep,
    scraper: ScraperDep,
    bronze: BronzeDep,
    pipeline: PipelineDep,
    catalog: CatalogDep,
) -> SearchResponse:
    """Con `url`: extraer -> Bronze -> Silver -> fragmentos -> orden por relevancia."""
    if body.url is not None:
        result = await store_bronze(bronze, await scraper.scrape(body.url), catalog)
        if result.bronze_id is None:
            code = result.error.code if result.error else "storage_error"
            raise ScrapeFailedError(f"No se pudo extraer la pagina ({code})")
        document = await asyncio.to_thread(pipeline.process, result.bronze_id, CleaningRules())
        body = body.model_copy(update={"silver_ids": [document.id]})
    return await asyncio.to_thread(service.search, body)
