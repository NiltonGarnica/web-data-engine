"""Crawling: descubre enlaces y delega cada extraccion en Scraper."""

from typing import Literal
from urllib.parse import urlsplit

from app.schemas.scraping import CrawlResult, ScrapeResult
from app.scraping.scraper import Scraper


async def crawl(scraper: Scraper, start_url: str, max_depth: int, max_pages: int) -> CrawlResult:
    """Recorrido en anchura, limitado al mismo host y respetando nofollow."""
    pages: list[ScrapeResult] = []
    seen = {start_url}
    level = [start_url]
    allowed_host: str | None = None
    stopped_by: Literal["exhausted", "max_pages"] = "exhausted"
    for depth in range(max_depth + 1):
        room = max_pages - len(pages)
        if len(level) > room:
            level, stopped_by = level[:room], "max_pages"
        if not level:
            break
        results = await scraper.scrape_many(level)
        pages += results
        if depth == 0 and results[0].final_url:
            allowed_host = urlsplit(results[0].final_url).hostname
        level = []
        if depth == max_depth:
            break
        seen.update(r.final_url for r in results if r.final_url)
        for result in results:
            if result.status != "success" or not result.document or not result.final_url:
                continue
            if urlsplit(result.final_url).hostname != allowed_host:
                continue
            if "nofollow" in ",".join(result.document.metadata.get("robots", [])).lower():
                continue
            for link in result.document.links:
                if (
                    link.url not in seen
                    and "nofollow" not in link.rel
                    and urlsplit(link.url).hostname == allowed_host
                ):
                    seen.add(link.url)
                    level.append(link.url)
    return CrawlResult(
        start_url=start_url, pages=pages, discovered=len(seen), stopped_by=stopped_by
    )
