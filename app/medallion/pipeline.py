"""Conecta la extraccion con las capas Medallion."""

import asyncio
import logging

from app.core.exceptions import StorageError
from app.medallion.bronze import BronzeStore
from app.schemas.scraping import ScrapeResult

logger = logging.getLogger(__name__)


async def store_bronze(store: BronzeStore, result: ScrapeResult) -> ScrapeResult:
    """Guarda si hay contenido. Si el disco falla, conserva la extraccion y lo avisa."""
    if result.raw_body is None:
        return result
    try:
        result.bronze_id = (await asyncio.to_thread(store.save, result)).id
    except StorageError as exc:
        logger.exception("no se pudo guardar en Bronze")
        result.warnings.append(exc.code)
    return result
