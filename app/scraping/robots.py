"""Consulta de robots.txt con cache por origen (RFC 9309)."""

import time
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

from app.core.exceptions import EngineError, RobotsDisallowedError
from app.scraping.safe_fetcher import SafeFetcher

CACHE_SECONDS = 3600
MAX_ROBOTS_BYTES = 512_000


class RobotsPolicy:
    def __init__(self, fetcher: SafeFetcher, user_agent: str, enabled: bool = True):
        self._fetcher = fetcher
        self._agent = user_agent.split("/")[0]
        self._enabled = enabled
        self._cache: dict[str, tuple[float, RobotFileParser]] = {}

    async def _rules(self, url: str) -> RobotFileParser:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        cached = self._cache.get(origin)
        if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
            return cached[1]
        parser = RobotFileParser()
        parser.modified()
        result = await self._fetcher.fetch(f"{origin}/robots.txt", max_bytes=MAX_ROBOTS_BYTES)
        if result.status >= 500:
            parser.disallow_all = True
        elif result.status >= 400:
            parser.allow_all = True
        else:
            parser.parse(result.body.decode("utf-8-sig", errors="replace").splitlines())
        self._cache[origin] = (time.monotonic(), parser)
        return parser

    async def check(self, url: str) -> float:
        """Lanza RobotsDisallowedError si no se permite. Devuelve crawl-delay (0 si no hay)."""
        if not self._enabled:
            return 0.0
        try:
            rules = await self._rules(url)
        except EngineError as exc:
            if exc.code in {"unsafe_destination", "invalid_url", "dns_error"}:
                raise
            # RFC 9309: si robots.txt es inalcanzable se asume que todo esta prohibido.
            raise RobotsDisallowedError(f"robots.txt no disponible ({exc.code})") from exc
        if not rules.can_fetch(self._agent, url):
            raise RobotsDisallowedError("robots.txt no permite acceder a esta URL")
        return float(rules.crawl_delay(self._agent) or 0)
