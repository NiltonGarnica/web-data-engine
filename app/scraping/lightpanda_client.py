"""Renderiza un documento en Lightpanda sin darle acceso directo a la red.

Todas las peticiones HTTP del navegador se interceptan y se sirven desde SafeFetcher.
Es necesario porque Lightpanda sigue redirecciones sin notificarlas al interceptor y porque
su contenedor alcanza servicios del equipo anfitrion.
"""

import asyncio
import logging
from dataclasses import dataclass, field

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Route
from playwright.async_api import TimeoutError as PlaywrightTimeout

from app.config import Settings
from app.core.exceptions import (
    BrowserUnavailableError,
    DocumentTooLargeError,
    EngineError,
    RenderError,
    ScrapeTimeoutError,
)
from app.scraping.browser_manager import BrowserManager
from app.scraping.safe_fetcher import FetchResult, HopCallback, SafeFetcher

logger = logging.getLogger(__name__)

ALLOWED_RESOURCES = {"document", "script", "fetch", "xhr"}
ALLOWED_METHODS = {"GET", "HEAD"}
DROP_HEADERS = set(
    "content-encoding content-length transfer-encoding connection keep-alive "
    "set-cookie alt-svc location".split()
)
FORWARD_HEADERS = set("accept accept-language content-type origin referer x-requested-with".split())
# Los canales que no pasan por el interceptor (WebSocket) se deshabilitan antes de cargar.
DISABLE_UNINTERCEPTED = """
for (const name of ['WebSocket', 'WebTransport', 'RTCPeerConnection', 'Worker', 'SharedWorker']) {
  try {
    Object.defineProperty(globalThis, name, {
      value: undefined, writable: false, configurable: false });
  } catch (e) {}
}
"""


@dataclass
class RenderResult:
    html: str = ""
    final_url: str = ""
    requests: int = 0
    blocked: int = 0
    warnings: list[str] = field(default_factory=list)


def _response_headers(result: FetchResult) -> dict[str, str]:
    return {k: v for k, v in result.headers.items() if k not in DROP_HEADERS}


class LightpandaClient:
    def __init__(self, settings: Settings, browsers: BrowserManager, fetcher: SafeFetcher):
        self._settings = settings
        self._browsers = browsers
        self._fetcher = fetcher

    async def render(self, document: FetchResult, on_hop: HopCallback) -> RenderResult:
        """`on_hop` se aplica tambien a navegaciones iniciadas por la propia pagina."""
        result = RenderResult(final_url=document.final_url)
        budget = self._settings.max_subrequest_bytes
        served_main = False

        async def handle(route: Route) -> None:
            nonlocal budget, served_main
            request = route.request
            try:
                if not served_main and request.is_navigation_request():
                    served_main = True
                    # 200 siempre: el estado real ya se conoce y no debe cortar el renderizado.
                    await route.fulfill(
                        status=200, headers=_response_headers(document), body=document.body
                    )
                    return
                result.requests += 1
                if (
                    request.resource_type not in ALLOWED_RESOURCES
                    or request.method not in ALLOWED_METHODS
                    or result.requests > self._settings.max_subrequests
                    or budget <= 0
                ):
                    result.blocked += 1
                    await route.abort()
                    return
                navigation = request.is_navigation_request()
                if navigation and "client_redirect" not in result.warnings:
                    result.warnings.append("client_redirect")
                headers = {k: v for k, v in request.headers.items() if k.lower() in FORWARD_HEADERS}
                fetched = await self._fetcher.fetch(
                    request.url,
                    method=request.method,
                    headers=headers,
                    max_bytes=budget,
                    on_hop=on_hop if navigation else None,
                )
                budget -= len(fetched.body)
                if len(fetched.body) > self._settings.cdp_max_body_bytes:
                    result.blocked += 1
                    if "oversized_subrequest" not in result.warnings:
                        result.warnings.append("oversized_subrequest")
                    await route.abort()
                    return
                await route.fulfill(
                    status=fetched.status, headers=_response_headers(fetched), body=fetched.body
                )
            except EngineError as exc:
                result.blocked += 1
                logger.info("subpeticion bloqueada", extra={"data": {"code": exc.code}})
                try:
                    await route.abort()
                except PlaywrightError:
                    pass
            except PlaywrightError:
                pass  # la pagina se cerro mientras se respondia

        async with self._browsers.page() as page:
            timeout_ms = self._settings.page_timeout_seconds * 1000
            try:
                await page.add_init_script(DISABLE_UNINTERCEPTED)
                await page.route("**/*", handle)
                await page.goto(
                    document.final_url, wait_until="domcontentloaded", timeout=timeout_ms
                )
                try:
                    await page.wait_for_load_state("load", timeout=min(5000, timeout_ms))
                except PlaywrightTimeout:
                    result.warnings.append("load_timeout")
                result.html = await asyncio.wait_for(page.content(), timeout_ms / 1000)
                result.final_url = page.url
            except (PlaywrightTimeout, TimeoutError) as exc:
                raise ScrapeTimeoutError("Tiempo de espera agotado al renderizar") from exc
            except PlaywrightError as exc:
                if "closed" in str(exc).lower():
                    raise BrowserUnavailableError("Se perdio la conexion CDP") from exc
                raise RenderError("Lightpanda no pudo renderizar la pagina") from exc
        if not served_main:
            raise RenderError("El navegador no solicito el documento principal")
        if len(result.html.encode("utf-8", "replace")) > self._settings.max_document_bytes:
            raise DocumentTooLargeError("El DOM renderizado supera el limite")
        return result
