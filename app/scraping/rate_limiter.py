"""Separacion minima entre peticiones de documento a un mismo host."""

import asyncio
import time


class HostRateLimiter:
    MAX_DELAY = 30.0

    def __init__(self, min_interval: float):
        self._min_interval = min_interval
        self._next_slot: dict[str, float] = {}

    async def wait(self, host: str, crawl_delay: float = 0.0) -> None:
        interval = min(max(self._min_interval, crawl_delay), self.MAX_DELAY)
        now = time.monotonic()
        # Sin await entre lectura y escritura: la reserva es atomica en el event loop.
        slot = max(now, self._next_slot.get(host, 0.0))
        self._next_slot[host] = slot + interval
        if slot > now:
            await asyncio.sleep(slot - now)
