from fastapi import APIRouter

from app.api.dependencies import ScraperDep
from app.schemas.scraping import (
    BatchRequest,
    CrawlRequest,
    CrawlResult,
    ScrapeRequest,
    ScrapeResult,
)
from app.scraping.crawler import crawl

router = APIRouter(tags=["scraping"])


def _shape(result: ScrapeResult, include_html: bool) -> ScrapeResult:
    if not include_html:
        result.source_html = result.rendered_html = None
    return result


@router.post("/scrape")
async def scrape(body: ScrapeRequest, scraper: ScraperDep) -> ScrapeResult:
    return _shape(await scraper.scrape(body.url), body.include_html)


@router.post("/scrape/batch")
async def scrape_batch(body: BatchRequest, scraper: ScraperDep) -> list[ScrapeResult]:
    return [_shape(r, body.include_html) for r in await scraper.scrape_many(body.urls)]


@router.post("/crawl")
async def crawl_site(body: CrawlRequest, scraper: ScraperDep) -> CrawlResult:
    result = await crawl(scraper, body.url, body.max_depth, body.max_pages)
    for page in result.pages:
        _shape(page, body.include_html)
    return result
