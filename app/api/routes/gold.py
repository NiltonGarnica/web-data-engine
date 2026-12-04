import asyncio
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.dependencies import GoldDep, SearchDep
from app.core.exceptions import DocumentNotFoundError
from app.schemas.gold import GoldPage, GoldReport, GoldResult

router = APIRouter(prefix="/gold", tags=["gold"])


@router.get("")
async def list_gold(
    store: GoldDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> GoldPage:
    return await asyncio.to_thread(store.list_results, limit, offset)


# "report" se declara antes que {result_id} para que no se interprete como identificador.
@router.post("/report")
async def build_report(store: GoldDep, search: SearchDep) -> GoldReport:
    """Genera tablas Parquet y estadisticas de la ultima version de cada documento."""

    def run() -> GoldReport:
        return store.build_report(search.scope(None, include_duplicates=True))

    return await asyncio.to_thread(run)


@router.get("/report")
async def latest_report(store: GoldDep) -> GoldReport:
    report = await asyncio.to_thread(store.latest_report)
    if report is None:
        raise DocumentNotFoundError("Todavia no hay reportes: usa POST /gold/report")
    return report


@router.get("/{result_id}")
async def get_gold(result_id: UUID, store: GoldDep) -> GoldResult:
    return await asyncio.to_thread(store.get_result, result_id)
