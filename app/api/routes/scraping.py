from fastapi import APIRouter

from app.api.dependencies import BronzeDep, ScraperDep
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
    result: ScrapeResult, store: BronzeStore, save: bool, include_html: bool
) -> ScrapeResult:
    if save:
        await store_bronze(store, result)
    if not include_html:
        result.source_html = result.rendered_html = None
    return result


@router.post("/scrape")
async def scrape(body: ScrapeRequest, scraper: ScraperDep, store: BronzeDep) -> ScrapeResult:
    result = await scraper.scrape(body.url)
    return await _finish(result, store, body.store, body.include_html)


@router.post("/scrape/batch")
async def scrape_batch(
    body: BatchRequest, scraper: ScraperDep, store: BronzeDep
) -> list[ScrapeResult]:
    results = await scraper.scrape_many(body.urls)
    return [await _finish(r, store, body.store, body.include_html) for r in results]


@router.post("/crawl")
async def crawl_site(body: CrawlRequest, scraper: ScraperDep, store: BronzeDep) -> CrawlResult:
    result = await crawl(scraper, body.url, body.max_depth, body.max_pages)
    for page in result.pages:
        await _finish(page, store, body.store, body.include_html)
    return result
