"""Reintentos limitados con espera exponencial y jitter."""

import asyncio
import random
from collections.abc import Awaitable, Callable

from app.core.exceptions import EngineError


async def run_with_retries[T](
    operation: Callable[[], Awaitable[T]], max_retries: int, base_delay: float
) -> T:
    """Reintenta solo errores transitorios."""
    attempt = 1
    while True:
        try:
            return await operation()
        except EngineError as exc:
            if not exc.transient or attempt > max_retries:
                raise
        await asyncio.sleep(base_delay * 2 ** (attempt - 1) * random.uniform(0.5, 1.5))
        attempt += 1
