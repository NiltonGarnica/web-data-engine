from typing import Annotated

from fastapi import Depends, Request

from app.medallion.bronze import BronzeStore
from app.scraping.scraper import Scraper


def get_scraper(request: Request) -> Scraper:
    return request.app.state.scraper


def get_bronze(request: Request) -> BronzeStore:
    return request.app.state.bronze


ScraperDep = Annotated[Scraper, Depends(get_scraper)]
BronzeDep = Annotated[BronzeStore, Depends(get_bronze)]
