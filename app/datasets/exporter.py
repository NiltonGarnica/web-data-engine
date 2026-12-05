"""Almacen versionado de datasets y exportacion a CSV, JSON, JSONL y Parquet."""

import json
import shutil
import threading
from pathlib import Path
from uuid import UUID, uuid4

import pyarrow as pa
import pyarrow.csv as pa_csv
import pyarrow.parquet as pq

from app.core.exceptions import DocumentNotFoundError, EngineOperationError
from app.medallion.storage import JsonCollection, write_atomic
from app.schemas.datasets import DatasetManifest, DatasetRecordOut, DatasetSummary

SPLITS = ("train", "validation", "test")


def flat(record: DatasetRecordOut) -> dict:
    """Fila exportada: contenido mas trazabilidad. Las listas anidadas se mantienen."""
    return {
        **record.content,
        "split": record.split,
        "record_id": record.id,
        "silver_id": str(record.silver_id) if record.silver_id else None,
        "bronze_id": str(record.bronze_id) if record.bronze_id else None,
    }


class DatasetStore:
    """data/datasets/<nombre>/v<n>/: manifest.json y un JSONL por division. Inmutable."""

    def __init__(self, data_directory: Path):
        self.root = Path(data_directory) / "datasets"
        self._index = JsonCollection(self.root / "_index", DatasetManifest)
        self._lock = threading.Lock()

    def save(self, name: str, build) -> DatasetManifest:
        """`build(version)` devuelve (manifiesto, registros). La version se reserva con candado."""
        with self._lock:
            manifest, records = build(self._next_version(name))
            folder = self.root / manifest.name / f"v{manifest.version}"
            temporary = self.root / f".tmp-{uuid4().hex}"
            try:
                for split in SPLITS:
                    lines = [r.model_dump_json() for r in records if r.split == split]
                    write_atomic(temporary / f"{split}.jsonl",
                                 ("\n".join(lines) + "\n" if lines else "").encode())  # fmt: skip
                write_atomic(temporary / "manifest.json",
                             manifest.model_dump_json(indent=2).encode())  # fmt: skip
                folder.parent.mkdir(parents=True, exist_ok=True)
                temporary.rename(folder)
            finally:
                shutil.rmtree(temporary, ignore_errors=True)
            self._index.put(manifest.id, manifest)
            return manifest

    def _next_version(self, name: str) -> int:
        existing = [m.version for m in self._index.all() if m.name == name]
        return max(existing, default=0) + 1

    def get(self, dataset_id: UUID) -> DatasetManifest:
        return self._index.get(dataset_id)

    def list(self) -> list[DatasetSummary]:
        return [
            DatasetSummary(id=m.id, name=m.name, version=m.version, kind=m.kind,
                           created_at=m.created_at, counts=m.counts, license=m.rights.license)
            for m in sorted(self._index.all(), key=lambda m: m.created_at, reverse=True)
        ]  # fmt: skip

    def _folder(self, manifest: DatasetManifest) -> Path:
        return self.root / manifest.name / f"v{manifest.version}"

    def records(self, dataset_id: UUID, split: str | None = None) -> list[DatasetRecordOut]:
        manifest = self.get(dataset_id)
        if split is not None and split not in SPLITS:
            raise DocumentNotFoundError(f"Division desconocida: {split}")
        found = []
        for name in [split] if split else SPLITS:
            path = self._folder(manifest) / f"{name}.jsonl"
            found += [DatasetRecordOut.model_validate_json(line)
                      for line in path.read_text("utf-8").splitlines() if line]  # fmt: skip
        return found

    def export(self, dataset_id: UUID, fmt: str, split: str | None = None) -> Path:
        manifest = self.get(dataset_id)
        if fmt == "csv" and manifest.kind == "conversation":
            raise EngineOperationError("Las conversaciones no caben en CSV: usa JSONL o Parquet")
        target = self._folder(manifest) / "exports" / f"{split or 'all'}.{fmt}"
        if target.exists():
            return target  # el dataset es inmutable: la exportacion tambien
        rows = [flat(r) for r in self.records(dataset_id, split)]
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f"{uuid4().hex}.tmp")
        if fmt == "jsonl":
            temporary.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                                 encoding="utf-8")  # fmt: skip
        elif fmt == "json":
            temporary.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        else:
            table = (
                pa.Table.from_pylist(rows)
                if rows
                else pa.table({"record_id": pa.array([], pa.string())})
            )
            if fmt == "parquet":
                pq.write_table(table, temporary)
            else:
                flat_table = table.select(
                    [c for c in table.column_names if not pa.types.is_list(table[c].type)]
                )
                pa_csv.write_csv(flat_table, temporary)
        temporary.replace(target)
        return target
