from fastapi import APIRouter

from app.api.dependencies import BronzeDep, CatalogDep, ScraperDep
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


@router.post("/scrape/batch")
async def scrape_batch(
    body: BatchRequest, scraper: ScraperDep, store: BronzeDep, catalog: CatalogDep
) -> list[ScrapeResult]:
    results = await scraper.scrape_many(body.urls)
    return [await _finish(r, store, catalog, body.store, body.include_html) for r in results]


@router.post("/crawl")
async def crawl_site(
    body: CrawlRequest, scraper: ScraperDep, store: BronzeDep, catalog: CatalogDep
) -> CrawlResult:
    result = await crawl(scraper, body.url, body.max_depth, body.max_pages)
    for page in result.pages:
        await _finish(page, store, catalog, body.store, body.include_html)
    return result
