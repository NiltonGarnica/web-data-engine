"""Conecta la extraccion con las capas Medallion."""

import asyncio
import logging
import threading
from typing import TYPE_CHECKING
from uuid import UUID

from app.core.exceptions import DatabaseError, EngineError, ProcessingError, StorageError
from app.medallion.bronze import BronzeStore
from app.medallion.silver import SilverStore, build_silver
from app.parsers.encoding import decode_html
from app.schemas.bronze import BronzeDocument
from app.schemas.scraping import ScrapeResult
from app.schemas.silver import CleaningRules, SilverDocument

if TYPE_CHECKING:
    from app.database.catalog import Catalog

logger = logging.getLogger(__name__)


async def store_bronze(
    store: BronzeStore, result: ScrapeResult, catalog: "Catalog | None" = None
) -> ScrapeResult:
    """Guarda si hay contenido. Si el disco o la base fallan, conserva la extraccion y avisa."""
    record = None
    if result.raw_body is not None:
        try:
            record = await asyncio.to_thread(store.save, result)
            result.bronze_id = record.id
        except StorageError as exc:
            logger.exception("no se pudo guardar en Bronze")
            result.warnings.append(exc.code)
    if catalog is not None:
        try:
            result.job_id = await asyncio.to_thread(catalog.record_scrape, result, record)
        except DatabaseError as exc:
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

    def __init__(self, bronze: BronzeStore, silver: SilverStore, catalog: "Catalog | None" = None):
        self._bronze = bronze
        self._silver = silver
        self._catalog = catalog
        # Comparar y guardar juntos: dos copias simultaneas no pueden quedar ambas como unicas.
        self._save_lock = threading.Lock()

    def process(self, bronze_id: UUID, rules: CleaningRules) -> SilverDocument:
        record = self._bronze.get(bronze_id)
        try:
            document = build_silver(record, read_html(self._bronze, record), rules)
            with self._save_lock:
                document = self._silver.save(document)
        except EngineError:
            self._set_status(bronze_id, "failed")
            raise
        except Exception as exc:
            logger.exception("fallo inesperado al procesar")
            self._set_status(bronze_id, "failed")
            raise ProcessingError("No se pudo procesar el documento") from exc
        self._bronze.set_status(bronze_id, "processed")
        if self._catalog is not None:
            try:
                self._catalog.record_silver(self._bronze.get(bronze_id), document)
            except DatabaseError as exc:
                # El documento ya esta en disco; se recupera con scripts.sincronizar.
                document.storage_warnings.append(exc.code)
        return document

    def _set_status(self, bronze_id: UUID, status: str) -> None:
        self._bronze.set_status(bronze_id, status)
        if self._catalog is not None:
            try:
                self._catalog.set_bronze_status(bronze_id, status)
            except DatabaseError:
                logger.warning("estado no actualizado en la base de datos")
