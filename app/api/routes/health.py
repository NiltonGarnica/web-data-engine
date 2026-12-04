import asyncio

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.dependencies import CatalogDep, ScraperDep
from app.core.exceptions import EngineError

router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
async def health() -> dict:
    return {"status": "ok"}


@router.get("/browser")
async def browser_health(scraper: ScraperDep):
    try:
        return {"status": "ok", **await scraper.browsers.health()}
    except EngineError as exc:
        return JSONResponse(
            {"status": "unavailable", "error": exc.code, "message": str(exc)}, status_code=503
        )


@router.get("/database")
async def database_health(catalog: CatalogDep):
    if catalog is None:
        return {"status": "not_configured"}
    try:
        info = await asyncio.to_thread(catalog.health)
    except EngineError as exc:
        return JSONResponse({"status": "unavailable", "error": exc.code}, status_code=503)
    return JSONResponse(info, status_code=200 if info["status"] == "ok" else 503)
