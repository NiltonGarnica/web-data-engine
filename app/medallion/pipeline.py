"""Conecta la extraccion con las capas Medallion."""

import asyncio
import logging
import threading
from uuid import UUID

from app.core.exceptions import EngineError, ProcessingError, StorageError
from app.medallion.bronze import BronzeStore
from app.medallion.silver import SilverStore, build_silver
from app.parsers.encoding import decode_html
from app.schemas.bronze import BronzeDocument
from app.schemas.scraping import ScrapeResult
from app.schemas.silver import CleaningRules, SilverDocument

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


def read_html(store: BronzeStore, record: BronzeDocument) -> str:
    """DOM renderizado si existe; si no, el original decodificado."""
    rendered = store.read_rendered(record)
    if rendered is not None:
        return rendered.decode("utf-8", "replace")
    return decode_html(store.read_raw(record), record.response_headers.get("content-type", ""))


class ProcessingPipeline:
    """Bronze -> Silver. Sincrono: desde codigo async usar asyncio.to_thread."""

    def __init__(self, bronze: BronzeStore, silver: SilverStore):
        self._bronze = bronze
        self._silver = silver
        # Comparar y guardar juntos: dos copias simultaneas no pueden quedar ambas como unicas.
        self._save_lock = threading.Lock()

    def process(self, bronze_id: UUID, rules: CleaningRules) -> SilverDocument:
        record = self._bronze.get(bronze_id)
        try:
            document = build_silver(record, read_html(self._bronze, record), rules)
            with self._save_lock:
                document = self._silver.save(document)
        except EngineError:
            self._bronze.set_status(bronze_id, "failed")
            raise
        except Exception as exc:
            logger.exception("fallo inesperado al procesar")
            self._bronze.set_status(bronze_id, "failed")
            raise ProcessingError("No se pudo procesar el documento") from exc
        self._bronze.set_status(bronze_id, "processed")
        return document
