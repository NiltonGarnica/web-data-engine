"""Ciclo de vida de Playwright y paginas de Lightpanda.

Lightpanda admite un contexto y una pagina por conexion CDP (verificado, ver docs/fase-0.md),
por eso cada pagina usa su conexion y un semaforo limita cuantas hay a la vez.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit, urlunsplit

import httpx
from playwright.async_api import Browser, Page, Playwright, async_playwright
from playwright.async_api import Error as PlaywrightError

from app.config import Settings
from app.core.exceptions import BrowserUnavailableError


class BrowserManager:
    def __init__(self, settings: Settings):
        self._settings = settings
        self._slots = asyncio.Semaphore(settings.max_concurrent_pages)
        self._playwright: Playwright | None = None
        self._start_lock = asyncio.Lock()

    async def _driver(self) -> Playwright:
        async with self._start_lock:
            if self._playwright is None:
                try:
                    self._playwright = await async_playwright().start()
                except NotImplementedError as exc:
                    raise BrowserUnavailableError(
                        "El event loop no permite subprocesos. En Windows use "
                        "--loop asyncio:ProactorEventLoop"
                    ) from exc
            return self._playwright

    @asynccontextmanager
    async def page(self) -> AsyncIterator[Page]:
        async with self._slots:
            driver = await self._driver()
            browser: Browser | None = None
            try:
                try:
                    browser = await driver.chromium.connect_over_cdp(
                        self._settings.lightpanda_cdp_url,
                        timeout=self._settings.browser_connect_timeout_seconds * 1000,
                    )
                    context = await browser.new_context()
                    page = await context.new_page()
                except PlaywrightError as exc:
                    raise BrowserUnavailableError("No se pudo abrir una pagina CDP") from exc
                yield page
            finally:
                if browser is not None:
                    try:
                        await asyncio.wait_for(browser.close(), 5)
                    except (PlaywrightError, TimeoutError):
                        pass  # la conexion ya estaba cerrada

    async def health(self) -> dict:
        """Consulta /json/version y ademas abre una pagina CDP real."""
        parts = urlsplit(self._settings.lightpanda_cdp_url)
        scheme = "https" if parts.scheme == "wss" else "http"
        try:
            async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
                response = await client.get(
                    urlunsplit((scheme, parts.netloc, "/json/version", "", ""))
                )
                response.raise_for_status()
                info = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise BrowserUnavailableError("Lightpanda no responde") from exc
        async with self.page():
            pass
        return {
            "browser": info.get("Browser"),
            "version": info.get("Lightpanda-Version"),
            "protocol": info.get("Protocol-Version"),
        }

    async def close(self) -> None:
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None
