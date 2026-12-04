from typing import Annotated

from fastapi import Depends, Request

from app.scraping.scraper import Scraper


def get_scraper(request: Request) -> Scraper:
    return request.app.state.scraper


ScraperDep = Annotated[Scraper, Depends(get_scraper)]
