"""Orquesta una extraccion: robots -> descarga segura -> renderizado -> parsing."""

import asyncio
import hashlib
import logging
import re
import time
from datetime import UTC, datetime
from urllib.parse import urlsplit

from app.config import Settings
from app.core.exceptions import EngineError, ScrapeTimeoutError, UnsupportedContentError
from app.core.security import normalize_url
from app.parsers.html_parser import parse_html
from app.schemas.scraping import ErrorInfo, ScrapeResult
from app.scraping.browser_manager import BrowserManager
from app.scraping.lightpanda_client import LightpandaClient, RenderResult
from app.scraping.rate_limiter import HostRateLimiter
from app.scraping.retry_policy import run_with_retries
from app.scraping.robots import RobotsPolicy
from app.scraping.safe_fetcher import FetchResult, SafeFetcher

logger = logging.getLogger(__name__)

HTML_TYPES = {"text/html", "application/xhtml+xml"}
TRANSIENT_STATUS = {429, 502, 503, 504}
_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([\w.:-]+)""", re.I)


class TransientStatusError(EngineError):
    code = "transient_status"
    transient = True

    def __init__(self, fetched: FetchResult):
        super().__init__(f"HTTP {fetched.status}")
        self.fetched = fetched


def decode_html(body: bytes, content_type: str) -> str:
    """BOM, luego cabecera, luego meta charset y por ultimo UTF-8."""
    if body.startswith(b"\xef\xbb\xbf"):
        return body.decode("utf-8-sig", errors="replace")
    candidates = []
    if header := re.search(r"charset\s*=\s*[\"']?([\w.:-]+)", content_type, re.I):
        candidates.append(header.group(1))
    if meta := _CHARSET.search(body[:4096]):
        candidates.append(meta.group(1).decode("ascii", errors="replace"))
    for name in candidates:
        try:
            return body.decode(name, errors="replace")
        except (LookupError, ValueError):
            continue
    return body.decode("utf-8", errors="replace")


class Scraper:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.fetcher = SafeFetcher(settings)
        self.browsers = BrowserManager(settings)
        self._client = LightpandaClient(settings, self.browsers, self.fetcher)
        self._robots = RobotsPolicy(self.fetcher, settings.user_agent, settings.respect_robots_txt)
        self._limiter = HostRateLimiter(settings.min_host_interval_seconds)
        self._slots = asyncio.Semaphore(settings.max_concurrent_pages)

    async def close(self) -> None:
        await self.browsers.close()
        await self.fetcher.close()

    async def _before_hop(self, url: str) -> None:
        delay = await self._robots.check(url)
        await self._limiter.wait(urlsplit(url).netloc, delay)

    async def _attempt(self, url: str) -> ScrapeResult:
        fetched = await self.fetcher.fetch(url, on_hop=self._before_hop)
        if fetched.status in TRANSIENT_STATUS:
            raise TransientStatusError(fetched)
        return await self._build(url, fetched)

    async def _build(self, url: str, fetched: FetchResult) -> ScrapeResult:
        if fetched.content_type not in HTML_TYPES:
            raise UnsupportedContentError(
                f"Tipo de contenido no soportado: {fetched.content_type or 'desconocido'}"
            )
        source = decode_html(fetched.body, fetched.headers.get("content-type", ""))
        if len(fetched.body) > self.settings.cdp_max_body_bytes:
            # No cabe en un mensaje CDP: se analiza el HTML recibido, sin ejecutar JavaScript.
            rendered = RenderResult(
                final_url=fetched.final_url, warnings=["not_rendered_cdp_limit"]
            )
        else:
            rendered = await self._client.render(fetched, self._before_hop)
        # El parsing consume CPU: se ejecuta fuera del event loop.
        document = await asyncio.to_thread(parse_html, rendered.html or source, rendered.final_url)
        warnings = list(rendered.warnings)
        if not document.text:
            warnings.append("no_visible_text")
        return ScrapeResult(
            url=url,
            status="success" if fetched.status < 400 else "http_error",
            final_url=rendered.final_url,
            http_status=fetched.status,
            redirects=fetched.redirects,
            content_type=fetched.content_type,
            raw_body=fetched.body,
            response_headers=fetched.headers,
            source_html=source,
            rendered_html=rendered.html or None,
            content_hash=hashlib.sha256(fetched.body).hexdigest(),
            size_bytes=len(fetched.body),
            document=document,
            subrequests=rendered.requests,
            blocked_subrequests=rendered.blocked,
            warnings=warnings,
            started_at=datetime.now(UTC),
            duration_ms=0,
        )

    async def scrape(self, url: str) -> ScrapeResult:
        """Los fallos esperados no se lanzan: se devuelven en `error`."""
        async with self._slots:
            return await self._scrape(url)

    async def _scrape(self, url: str) -> ScrapeResult:
        started_at, start = datetime.now(UTC), time.perf_counter()
        attempts = 0

        async def operation() -> ScrapeResult:
            nonlocal attempts
            attempts += 1
            try:
                # El doble deja margen para esperas de cortesia (robots y limite por host).
                async with asyncio.timeout(self.settings.page_timeout_seconds * 2):
                    return await self._attempt(normalized)
            except TimeoutError as exc:
                raise ScrapeTimeoutError("La extraccion supero el tiempo maximo") from exc

        try:
            normalized = normalize_url(url)
            try:
                result = await run_with_retries(
                    operation, self.settings.max_retries, self.settings.retry_base_delay_seconds
                )
            except TransientStatusError as exc:
                # Reintentos agotados: se conserva la respuesta de error recibida.
                result = await self._build(normalized, exc.fetched)
            result.url = url
        except EngineError as exc:
            result = ScrapeResult(
                url=url,
                status="failed",
                started_at=started_at,
                duration_ms=0,
                error=ErrorInfo(code=exc.code, message=str(exc)),
            )
        result.attempts = attempts
        result.started_at = started_at
        result.duration_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.info(
            "extraccion terminada",
            extra={
                "data": {
                    "url": url,
                    "status": result.status,
                    "http_status": result.http_status,
                    "error": result.error.code if result.error else None,
                    "attempts": attempts,
                    "duration_ms": result.duration_ms,
                }
            },
        )
        return result

    async def scrape_many(self, urls: list[str]) -> list[ScrapeResult]:
        """Conserva el orden. `_slots` limita la concurrencia."""
        return list(await asyncio.gather(*(self.scrape(u) for u in urls)))
