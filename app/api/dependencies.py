from typing import Annotated

from fastapi import Depends, Request

from app.core.exceptions import NotConfiguredError
from app.database.catalog import Catalog
from app.medallion.bronze import BronzeStore
from app.medallion.gold import GoldStore
from app.medallion.pipeline import ProcessingPipeline
from app.medallion.silver import SilverStore
from app.scraping.scraper import Scraper
from app.services.context import ContextService
from app.services.datasets import DatasetService
from app.services.llm import LLMService
from app.services.search import SearchService
from app.services.tasks import TaskManager


def get_scraper(request: Request) -> Scraper:
    return request.app.state.scraper


def get_bronze(request: Request) -> BronzeStore:
    return request.app.state.bronze


ScraperDep = Annotated[Scraper, Depends(get_scraper)]
BronzeDep = Annotated[BronzeStore, Depends(get_bronze)]


def get_silver(request: Request) -> SilverStore:
    return request.app.state.silver


def get_pipeline(request: Request) -> ProcessingPipeline:
    return request.app.state.pipeline


SilverDep = Annotated[SilverStore, Depends(get_silver)]
PipelineDep = Annotated[ProcessingPipeline, Depends(get_pipeline)]


def get_catalog(request: Request) -> Catalog | None:
    return request.app.state.catalog


def require_catalog(request: Request) -> Catalog:
    catalog = request.app.state.catalog
    if catalog is None:
        raise NotConfiguredError("Esta funcion necesita DATABASE_URL")
    return catalog


CatalogDep = Annotated[Catalog | None, Depends(get_catalog)]
RequiredCatalogDep = Annotated[Catalog, Depends(require_catalog)]


def get_search(request: Request) -> SearchService:
    return request.app.state.search


SearchDep = Annotated[SearchService, Depends(get_search)]


def get_context(request: Request) -> ContextService:
    return request.app.state.context


ContextDep = Annotated[ContextService, Depends(get_context)]


def get_gold(request: Request) -> GoldStore:
    return request.app.state.gold


GoldDep = Annotated[GoldStore, Depends(get_gold)]


def get_tasks(request: Request) -> TaskManager:
    return request.app.state.tasks


TasksDep = Annotated[TaskManager, Depends(get_tasks)]


def get_datasets(request: Request) -> DatasetService:
    return request.app.state.datasets


DatasetsDep = Annotated[DatasetService, Depends(get_datasets)]


def get_llm(request: Request) -> LLMService:
    return request.app.state.llm


LLMDep = Annotated[LLMService, Depends(get_llm)]
