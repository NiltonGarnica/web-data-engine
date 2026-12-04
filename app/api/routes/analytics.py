import asyncio

from fastapi import APIRouter

from app.api.dependencies import BronzeDep, CatalogDep, GoldDep, SearchDep
from app.schemas.analytics import Analytics
from app.services.analytics import collect

router = APIRouter(tags=["analytics"])


@router.get("/analytics")
async def analytics(
    bronze: BronzeDep, search: SearchDep, gold: GoldDep, catalog: CatalogDep
) -> Analytics:
    return await asyncio.to_thread(collect, bronze, search, gold, catalog)
