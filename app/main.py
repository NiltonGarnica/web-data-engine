from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.routes import (
    analytics,
    benchmark,
    bronze,
    context,
    datasets,
    gold,
    health,
    jobs,
    llm,
    processing,
    scraping,
    search,
    tasks,
)
from app.config import get_settings
from app.core.exceptions import EngineError
from app.core.logging import configure_logging
from app.core.rate_limit import RateLimiter
from app.database.catalog import Catalog
from app.database.connection import Database
from app.datasets.exporter import DatasetStore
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
from app.web import routes as web


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    app.state.settings = settings
    app.state.rate_limiter = (
        RateLimiter(
            settings.rate_limit_per_minute,
            settings.rate_limit_burst,
            settings.rate_limit_expensive_per_minute,
            settings.rate_limit_expensive_burst,
        )
        if settings.rate_limit_enabled
        else None
    )
    app.state.tasks = TaskManager()
    app.state.scraper = Scraper(settings)
    app.state.bronze = BronzeStore(settings.data_directory)
    app.state.silver = SilverStore(settings.data_directory)
    app.state.gold = GoldStore(settings.data_directory)
    app.state.search = SearchService(app.state.silver)
    app.state.context = ContextService(app.state.search, app.state.bronze)
    client = None
    if settings.llm_enabled:
        from app.llm.client import ClaudeClient

        client = ClaudeClient(timeout=settings.llm_timeout_seconds)
    app.state.llm = LLMService(
        client, settings.llm_model, settings.llm_judge_model, app.state.search,
        app.state.context, settings.data_directory,
    )  # fmt: skip
    database = None
    if settings.database_url is not None:
        database = Database(settings.database_url.get_secret_value())
    app.state.catalog = Catalog(database) if database else None
    app.state.datasets = DatasetService(
        DatasetStore(settings.data_directory), app.state.search, app.state.catalog
    )
    app.state.pipeline = ProcessingPipeline(app.state.bronze, app.state.silver, app.state.catalog)
    yield
    await app.state.tasks.close()
    await app.state.scraper.close()
    if database:
        database.close()


app = FastAPI(title="Web Data Engine", version="1.0.0", lifespan=lifespan)
# La API es local: rechazar otros Host impide que una web la alcance por DNS rebinding.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
app.include_router(health.router)
app.include_router(scraping.router)
app.include_router(bronze.router)
app.include_router(processing.router)
app.include_router(jobs.router)
app.include_router(search.router)
app.include_router(context.router)
app.include_router(gold.router)
app.include_router(tasks.router)
app.include_router(analytics.router)
app.include_router(benchmark.router)
app.include_router(datasets.router)
app.include_router(llm.router)
app.include_router(web.router)
app.include_router(web.actions)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")

# Solo se permiten estos origenes externos: tipografias y tres bibliotecas con version fija.
CSP = (
    "default-src 'self'; "
    "script-src 'self' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


@app.middleware("http")
async def limits(request: Request, call_next):
    """Tamano maximo de peticion y limite de peticiones por cliente."""
    settings = get_settings()
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > settings.max_request_bytes:
        return JSONResponse(
            {"error": {"code": "request_too_large", "message": "Peticion demasiado grande"}},
            status_code=413,
        )
    limiter = getattr(app.state, "rate_limiter", None)
    if limiter is not None and request.url.path not in {"/health", "/health/browser"}:
        client = request.client.host if request.client else "desconocido"
        wait = limiter.take(client, limiter.kind(request.method, request.url.path))
        if wait:
            return JSONResponse(
                {"error": {"code": "rate_limited", "message": "Demasiadas peticiones"}},
                status_code=429,
                headers={"Retry-After": str(max(1, round(wait)))},
            )
    return await call_next(request)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    if request.url.path.startswith("/ui"):
        response.headers["Content-Security-Policy"] = CSP
        response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/", include_in_schema=False)
async def root() -> RedirectResponse:
    return RedirectResponse("/ui")


_STATUS = {
    "document_not_found": 404,
    "database_error": 503,
    "not_configured": 503,
    "scrape_failed": 502,
    "busy": 409,
    "llm_error": 502,
    "llm_refusal": 422,
}


@app.exception_handler(EngineError)
async def engine_error(request: Request, exc: EngineError) -> JSONResponse:
    status = _STATUS.get(exc.code, 500)
    return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=status)
