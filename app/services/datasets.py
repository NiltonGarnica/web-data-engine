"""Crea datasets a partir de Silver o de ejemplos revisados y los registra."""

from app.core.exceptions import DatabaseError
from app.database.catalog import Catalog
from app.datasets.builder import build_document_records, build_example_records, manifest
from app.datasets.exporter import DatasetStore
from app.optimization.token_counter import ApproximateCounter
from app.schemas.datasets import DatasetManifest, DocumentDatasetRequest, ExampleDatasetRequest
from app.services.search import SearchService


class DatasetService:
    def __init__(self, store: DatasetStore, search: SearchService, catalog: Catalog | None):
        self.store = store
        self._search = search
        self._catalog = catalog
        self.counter = ApproximateCounter()

    def preview(self, request: DocumentDatasetRequest) -> dict:
        """Cuantos registros saldrian, sin guardar nada."""
        documents = self._search.scope(None, include_duplicates=True)
        records, rejected, duplicates, merged = build_document_records(
            request, documents, self.counter
        )
        counts = {s: sum(r.split == s for r in records) for s in ("train", "validation", "test")}
        return {"records": len(records), "counts": counts, "rejected": len(rejected),
                "duplicates_removed": duplicates, "examples": records[:5]}  # fmt: skip

    def create(self, request: DocumentDatasetRequest | ExampleDatasetRequest) -> DatasetManifest:
        if isinstance(request, DocumentDatasetRequest):
            documents = self._search.scope(None, include_duplicates=True)
            built = build_document_records(request, documents, self.counter)
        else:
            built = build_example_records(request)
        records = built[0]

        def build(version: int):
            return manifest(request, version, *built, self.counter), records

        result = self.store.save(request.name, build)
        if self._catalog is not None:
            try:
                self._catalog.record_dataset(result, records, self.store.root)
            except DatabaseError:
                # El dataset ya esta en disco; scripts.sincronizar lo registra despues.
                result.storage_warnings.append("database_error")
        return result
