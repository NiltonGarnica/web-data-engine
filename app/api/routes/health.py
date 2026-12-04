from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.dependencies import ScraperDep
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
