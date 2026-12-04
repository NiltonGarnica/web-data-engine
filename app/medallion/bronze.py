"""Capa Bronze: conserva los bytes originales sin alterarlos.

    content/ab/<sha256>.bin   contenido inmutable; identico contenido se guarda una sola vez
    documents/<id>.json       un registro por extraccion, que apunta al contenido

El contenido se escribe antes que el registro: un fallo a mitad puede dejar un archivo sin
referencias, pero nunca un registro que apunte a algo inexistente.
"""

import hashlib
import threading
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from app.core.exceptions import CorruptDocumentError, StorageError
from app.medallion.storage import JsonCollection, write_atomic
from app.schemas.bronze import BronzeDocument, BronzePage, BronzeSummary
from app.schemas.scraping import ScrapeResult

# Cabeceras que pueden llevar sesiones: no aportan a la trazabilidad.
_SENSITIVE_HEADERS = {"set-cookie", "www-authenticate", "proxy-authenticate"}


class BronzeStore:
    """Operaciones sincronas de disco; desde codigo async usar asyncio.to_thread."""

    def __init__(self, data_directory: Path):
        self._root = Path(data_directory) / "bronze"
        self._records = JsonCollection(self._root / "documents", BronzeDocument)
        self._content_lock = threading.Lock()
        self._status_lock = threading.Lock()

    @staticmethod
    def _relative(digest: str) -> str:
        return f"content/{digest[:2]}/{digest}.bin"

    def _put(self, data: bytes) -> tuple[str, str]:
        digest = hashlib.sha256(data).hexdigest()
        relative = self._relative(digest)
        path = self._root / relative
        with self._content_lock:
            # Si ya existe pero esta danado, se reescribe con los bytes correctos.
            if not self._intact(path, digest):
                write_atomic(path, data)
        return digest, relative

    @staticmethod
    def _intact(path: Path, digest: str) -> bool:
        try:
            return hashlib.sha256(path.read_bytes()).hexdigest() == digest
        except OSError:
            return False

    def save(self, result: ScrapeResult) -> BronzeDocument:
        if (
            result.raw_body is None
            or result.document is None
            or result.final_url is None
            or result.http_status is None
        ):
            raise ValueError("Solo se guardan extracciones con contenido")
        digest, raw_path = self._put(result.raw_body)
        rendered_hash = rendered_path = rendered_size = None
        if result.rendered_html is not None:
            rendered = result.rendered_html.encode("utf-8", "surrogatepass")
            rendered_hash, rendered_path = self._put(rendered)
            rendered_size = len(rendered)
        document = result.document
        record = BronzeDocument(
            id=uuid4(),
            url=result.url,
            final_url=result.final_url,
            redirects=result.redirects,
            http_status=result.http_status,
            content_type=result.content_type or "",
            content_hash=digest,
            raw_content_path=raw_path,
            size_bytes=len(result.raw_body),
            rendered_hash=rendered_hash,
            rendered_content_path=rendered_path,
            rendered_size_bytes=rendered_size,
            response_headers={
                k: v for k, v in result.response_headers.items() if k not in _SENSITIVE_HEADERS
            },
            title=document.title,
            metadata={
                "language": document.language,
                "canonical_url": document.canonical_url,
                "meta": document.metadata,
            },
            links=document.links,
            warnings=result.warnings,
            attempts=result.attempts,
            scraped_at=result.started_at,
            duration_ms=result.duration_ms,
            created_at=datetime.now(UTC),
        )
        self._records.put(record.id, record)
        return record

    def get(self, document_id: UUID) -> BronzeDocument:
        return self._records.get(document_id)

    def set_status(self, document_id: UUID, status: str) -> None:
        """Unico campo mutable: el contenido y sus metadatos no cambian."""
        with self._status_lock:
            record = self._records.get(document_id)
            self._records.put(document_id, record.model_copy(update={"processing_status": status}))

    def _read_verified(self, digest: str) -> bytes:
        # La ruta se deriva del hash validado, no del texto guardado en el registro.
        try:
            data = (self._root / self._relative(digest)).read_bytes()
        except FileNotFoundError as exc:
            raise CorruptDocumentError("Falta el contenido en Bronze") from exc
        except OSError as exc:
            raise StorageError("No se pudo leer Bronze") from exc
        if hashlib.sha256(data).hexdigest() != digest:
            raise CorruptDocumentError("El contenido no coincide con su SHA-256")
        return data

    def read_raw(self, record: BronzeDocument) -> bytes:
        return self._read_verified(record.content_hash)

    def read_rendered(self, record: BronzeDocument) -> bytes | None:
        return self._read_verified(record.rendered_hash) if record.rendered_hash else None

    def ids(self) -> tuple[UUID, ...]:
        return tuple(self._records.ids())

    def list(self, limit: int = 50, offset: int = 0) -> BronzePage:
        """Mas recientes primero. Lee todos los registros; la Fase 6 lo indexa en PostgreSQL."""
        records = self._records.all()
        records.sort(key=lambda r: r.created_at, reverse=True)
        page = records[offset : offset + limit]
        return BronzePage(
            total=len(records),
            items=[BronzeSummary.model_validate(r.model_dump()) for r in page],
        )
