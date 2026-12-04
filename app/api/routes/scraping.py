from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.dependencies import BronzeDep, CatalogDep, ScraperDep, TasksDep
from app.database.catalog import Catalog
from app.medallion.bronze import BronzeStore
from app.medallion.pipeline import store_bronze
from app.schemas.scraping import (
    BatchRequest,
    CrawlRequest,
    CrawlResult,
    ScrapeRequest,
    ScrapeResult,
)
from app.schemas.tasks import TaskInfo
from app.scraping.crawler import crawl

router = APIRouter(tags=["scraping"])


async def _finish(
    result: ScrapeResult,
    store: BronzeStore,
    catalog: Catalog | None,
    save: bool,
    include_html: bool,
) -> ScrapeResult:
    if save:
        await store_bronze(store, result, catalog)
    if not include_html:
        result.source_html = result.rendered_html = None
    return result


@router.post("/scrape")
async def scrape(
    body: ScrapeRequest, scraper: ScraperDep, store: BronzeDep, catalog: CatalogDep
) -> ScrapeResult:
    result = await scraper.scrape(body.url)
    return await _finish(result, store, catalog, body.store, body.include_html)


@router.post("/scrape/batch", response_model=None)
async def scrape_batch(
    body: BatchRequest,
    scraper: ScraperDep,
    store: BronzeDep,
    catalog: CatalogDep,
    tasks: TasksDep,
    background: bool = False,
) -> list[ScrapeResult] | JSONResponse:
    """Con ?background=true responde 202 y el resultado se consulta en /tasks/{id}."""

    async def work(progress=lambda _: None) -> list[ScrapeResult]:
        results = await scraper.scrape_many(body.urls)
        progress(f"{len(results)} paginas extraidas")
        return [await _finish(r, store, catalog, body.store, body.include_html) for r in results]

    if background:
        return _accepted(tasks.submit("scrape_batch", work))
    return await work()


@router.post("/crawl", response_model=None)
async def crawl_site(
    body: CrawlRequest,
    scraper: ScraperDep,
    store: BronzeDep,
    catalog: CatalogDep,
    tasks: TasksDep,
    background: bool = False,
) -> CrawlResult | JSONResponse:
    async def work(progress=lambda _: None) -> CrawlResult:
        result = await crawl(scraper, body.url, body.max_depth, body.max_pages)
        progress(f"{len(result.pages)} paginas recorridas")
        for page in result.pages:
            await _finish(page, store, catalog, body.store, body.include_html)
        return result

    if background:
        return _accepted(tasks.submit("crawl", work))
    return await work()


def _accepted(task: TaskInfo) -> JSONResponse:
    return JSONResponse(
        task.model_dump(mode="json"), status_code=202, headers={"Location": f"/tasks/{task.id}"}
    )
