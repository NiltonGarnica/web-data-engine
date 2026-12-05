"""Indice de las capas en PostgreSQL.

Los archivos son la fuente de verdad: si la base de datos cae, el trabajo no se pierde y `sync`
la reconstruye despues.
"""

import json
import logging
from uuid import UUID

from app.core.exceptions import DatabaseError, EngineError
from app.database.connection import Database
from app.database.repositories import benchmarks, datasets, documents, gold, jobs
from app.medallion.bronze import BronzeStore
from app.medallion.silver import SilverStore
from app.schemas.benchmark import BenchmarkReport
from app.schemas.bronze import BronzeDocument, BronzePage
from app.schemas.gold import GoldResult as GoldRecord
from app.schemas.jobs import JobInfo, SyncReport
from app.schemas.scraping import ScrapeResult
from app.schemas.silver import SilverDocument, SilverPage

logger = logging.getLogger(__name__)


class Catalog:
    def __init__(self, database: Database):
        self.database = database

    def record_scrape(self, result: ScrapeResult, record: BronzeDocument | None) -> UUID:
        """Trabajo y documento en la misma transaccion."""
        with self.database.session() as session:
            job_id = jobs.add_job(session, result)
            if record is not None:
                documents.save_bronze(session, record, job_id)
        return job_id

    def record_silver(self, record: BronzeDocument, document: SilverDocument) -> None:
        with self.database.session() as session:
            documents.save_bronze(session, record)
            documents.save_silver(session, document)

    def record_gold(self, record: GoldRecord) -> None:
        with self.database.session() as session:
            gold.save_gold(session, record)

    def record_dataset(self, manifest, records, root) -> None:
        path = f"datasets/{manifest.name}/v{manifest.version}"
        with self.database.session() as session:
            datasets.save_dataset(session, manifest, records, path)

    def set_bronze_status(self, document_id: UUID, status: str) -> None:
        with self.database.session() as session:
            documents.set_bronze_status(session, document_id, status)

    def job(self, job_id: UUID) -> JobInfo:
        with self.database.session() as session:
            return jobs.get_job(session, job_id)

    def list_bronze(self, limit: int, offset: int) -> BronzePage:
        with self.database.session() as session:
            return documents.list_bronze(session, limit, offset)

    def list_silver(self, limit: int, offset: int, bronze_id: UUID | None) -> SilverPage:
        with self.database.session() as session:
            return documents.list_silver(session, limit, offset, bronze_id)

    def health(self) -> dict:
        current, expected = self.database.revision()
        return {
            "status": "ok" if current == expected else "migration_required",
            "revision": current,
            "expected_revision": expected,
        }

    def sync(
        self,
        bronze: BronzeStore,
        silver: SilverStore,
        benchmark_dir=None,
        gold_store=None,
        dataset_store=None,
    ) -> SyncReport:
        """Reconstruye el indice desde los archivos. Un registro danado no detiene al resto."""
        current, expected = self.database.revision()
        if current != expected:
            raise DatabaseError("Faltan migraciones: ejecuta alembic upgrade head")
        report = SyncReport()

        def attempt(label: str, action) -> bool:
            try:
                with self.database.session() as session:
                    action(session)
                return True
            except EngineError as exc:
                report.errors.append(f"{label}: {exc.code}")
                return False

        for identifier in bronze.ids():
            try:
                record = bronze.get(identifier)
            except EngineError as exc:
                report.errors.append(f"bronze {identifier}: {exc.code}")
                continue
            report.bronze += attempt(
                f"bronze {identifier}", lambda s, r=record: documents.save_bronze(s, r)
            )
        items = []
        for identifier in silver.ids():
            try:
                items.append(silver.get(identifier))
            except EngineError as exc:
                report.errors.append(f"silver {identifier}: {exc.code}")
        # Por fecha: un duplicado siempre es posterior al documento al que apunta.
        for item in sorted(items, key=lambda d: d.created_at):
            report.silver += attempt(
                f"silver {item.id}", lambda s, d=item: documents.save_silver(s, d)
            )
        for path in sorted(benchmark_dir.glob("*.json")) if benchmark_dir else []:
            try:
                data = BenchmarkReport.model_validate(json.loads(path.read_text(encoding="utf-8")))
            except ValueError:
                report.errors.append(f"benchmark {path.name}: formato no valido")
                continue
            report.benchmarks += attempt(
                f"benchmark {path.name}", lambda s, d=data: benchmarks.save_report(s, d)
            )
        for identifier in gold_store.result_ids() if gold_store else []:
            try:
                item = gold_store.get_result(identifier)
            except EngineError as exc:
                report.errors.append(f"gold {identifier}: {exc.code}")
                continue
            report.gold += attempt(f"gold {identifier}", lambda s, g=item: gold.save_gold(s, g))
        for summary in dataset_store.list() if dataset_store else []:
            try:
                manifest = dataset_store.get(summary.id)
                records = dataset_store.records(summary.id)
            except (EngineError, OSError, ValueError):
                report.errors.append(f"dataset {summary.id}: ilegible")
                continue
            path = f"datasets/{manifest.name}/v{manifest.version}"
            report.datasets += attempt(
                f"dataset {summary.id}",
                lambda s, m=manifest, r=records, p=path: datasets.save_dataset(s, m, r, p),
            )
        return report
