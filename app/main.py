from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.routes import health, scraping
from app.config import get_settings
from app.core.logging import configure_logging
from app.scraping.scraper import Scraper


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    app.state.scraper = Scraper(settings)
    yield
    await app.state.scraper.close()


app = FastAPI(title="Web Data Engine", version="0.1.0", lifespan=lifespan)
# La API es local: rechazar otros Host impide que una web la alcance por DNS rebinding.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
app.include_router(health.router)
app.include_router(scraping.router)
