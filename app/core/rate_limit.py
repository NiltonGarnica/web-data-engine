"""Limite de peticiones por cliente con cubo de fichas (token bucket).

Dos clases: las costosas (extraer, recorrer, medir, crear datasets) y el resto. En memoria:
vale para un solo proceso de servidor, que es como se ejecuta este motor.
"""

import time
from dataclasses import dataclass

EXPENSIVE = (
    ("POST", "/scrape"),
    ("POST", "/crawl"),
    ("POST", "/benchmark"),
    ("POST", "/datasets"),
    ("POST", "/ui/scrape"),
    ("POST", "/ui/benchmark"),
    ("POST", "/ui/datasets"),
)


@dataclass
class Bucket:
    tokens: float
    updated: float


class RateLimiter:
    MAX_CLIENTS = 10_000

    def __init__(
        self, per_minute: float, burst: int, expensive_per_minute: float, expensive_burst: int
    ):
        self._limits = {
            "default": (per_minute / 60, burst),
            "expensive": (expensive_per_minute / 60, expensive_burst),
        }
        self._buckets: dict[tuple[str, str], Bucket] = {}

    @staticmethod
    def kind(method: str, path: str) -> str:
        return (
            "expensive"
            if any(method == m and path.startswith(p) for m, p in EXPENSIVE)
            else "default"
        )

    def take(self, client: str, kind: str) -> float:
        """0 si se permite; si no, segundos que hay que esperar."""
        rate, burst = self._limits[kind]
        now = time.monotonic()
        key = (client, kind)
        bucket = self._buckets.get(key)
        if bucket is None:
            if len(self._buckets) >= self.MAX_CLIENTS:
                self._buckets.clear()  # evita crecer sin limite con muchas direcciones
            bucket = self._buckets[key] = Bucket(float(burst), now)
        bucket.tokens = min(burst, bucket.tokens + (now - bucket.updated) * rate)
        bucket.updated = now
        if bucket.tokens >= 1:
            bucket.tokens -= 1
            return 0.0
        return (1 - bucket.tokens) / rate if rate else 60.0
