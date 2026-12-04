from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.routes import bronze, health, processing, scraping
from app.config import get_settings
from app.core.exceptions import EngineError
from app.core.logging import configure_logging
from app.medallion.bronze import BronzeStore
from app.medallion.pipeline import ProcessingPipeline
from app.medallion.silver import SilverStore
from app.scraping.scraper import Scraper


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    app.state.scraper = Scraper(settings)
    app.state.bronze = BronzeStore(settings.data_directory)
    app.state.silver = SilverStore(settings.data_directory)
    app.state.pipeline = ProcessingPipeline(app.state.bronze, app.state.silver)
    yield
    await app.state.scraper.close()


app = FastAPI(title="Web Data Engine", version="0.1.0", lifespan=lifespan)
# La API es local: rechazar otros Host impide que una web la alcance por DNS rebinding.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
app.include_router(health.router)
app.include_router(scraping.router)
app.include_router(bronze.router)
app.include_router(processing.router)


@app.exception_handler(EngineError)
async def engine_error(request: Request, exc: EngineError) -> JSONResponse:
    status = 404 if exc.code == "document_not_found" else 500
    return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=status)
