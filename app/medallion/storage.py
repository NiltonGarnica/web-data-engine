"""Escritura atomica y coleccion de registros JSON compartidas por las capas."""

import os
import time
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import BaseModel, ValidationError

from app.core.exceptions import CorruptDocumentError, DocumentNotFoundError, StorageError


def _replace(source: Path, target: Path, attempts: int = 5) -> None:
    """Windows rechaza el reemplazo mientras otro proceso (o antivirus) lee el destino."""
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.02 * 2**attempt)


def write_atomic(path: Path, data: bytes) -> None:
    """Escribe en un temporal y lo renombra: nunca queda un archivo a medias."""
    temporary = path.with_name(f"{uuid4().hex}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with temporary.open("wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        _replace(temporary, path)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise StorageError(f"No se pudo escribir ({type(exc).__name__})") from exc


class JsonCollection[T: BaseModel]:
    """Un archivo JSON por registro, identificado por UUID (nunca puede contener una ruta)."""

    def __init__(self, directory: Path, model: type[T]):
        self._directory = directory
        self._model = model

    def put(self, id: UUID, record: T) -> None:
        data = record.model_dump_json(indent=2).encode("utf-8", "replace")
        write_atomic(self._directory / f"{id}.json", data)

    def get(self, id: UUID) -> T:
        try:
            data = (self._directory / f"{id}.json").read_bytes()
        except FileNotFoundError as exc:
            raise DocumentNotFoundError(f"No existe el documento {id}") from exc
        except OSError as exc:
            raise StorageError("No se pudo leer el registro") from exc
        try:
            return self._model.model_validate_json(data)
        except ValidationError as exc:
            raise CorruptDocumentError(f"Registro danado: {id}") from exc

    def ids(self) -> list[UUID]:
        return [UUID(path.stem) for path in self._directory.glob("*.json")]

    def all(self) -> list[T]:
        return [self.get(identifier) for identifier in self.ids()]
