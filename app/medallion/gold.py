"""Capa Gold: resultados listos para consumir y tablas analiticas de la coleccion."""

import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from app.engines.polars_engine import PolarsEngine
from app.engines.silver_records import (
    BLOCK_SCHEMA,
    DOCUMENT_SCHEMA,
    block_records,
    document_records,
)
from app.medallion.storage import JsonCollection
from app.schemas.context import ContextRequest, ContextResponse
from app.schemas.engines import Aggregation
from app.schemas.gold import DomainStats, GoldPage, GoldReport, GoldResult, GoldSummary
from app.schemas.silver import SilverDocument


class GoldStore:
    def __init__(self, data_directory: Path):
        self.root = Path(data_directory) / "gold"
        self._results = JsonCollection(self.root / "results", GoldResult)
        self._reports = JsonCollection(self.root / "reports", GoldReport)

    def save_result(
        self, request: ContextRequest, response: ContextResponse, silver_ids: list[UUID]
    ) -> GoldResult:
        refs = response.references
        result = GoldResult(
            id=uuid4(),
            query=response.query,
            method=response.method,
            budget_tokens=response.budget_tokens,
            chunk_tokens=request.chunk_tokens,
            context=response.context,
            references=refs,
            tokens=response.tokens,
            token_counter=response.token_counter,
            exact_tokens=response.exact_tokens,
            whole_documents=response.whole_documents,
            relevance_score=round(sum(r.relevance for r in refs) / len(refs), 4) if refs else 0.0,
            silver_ids=silver_ids,
            created_at=datetime.now(UTC),
        )
        self._results.put(result.id, result)
        return result

    def get_result(self, result_id: UUID) -> GoldResult:
        return self._results.get(result_id)

    def result_ids(self) -> list[UUID]:
        return self._results.ids()

    def list_results(self, limit: int = 50, offset: int = 0) -> GoldPage:
        items = sorted(self._results.all(), key=lambda r: r.created_at, reverse=True)
        return GoldPage(
            total=len(items),
            items=[
                GoldSummary(
                    id=r.id,
                    query=r.query,
                    method=r.method,
                    references=len(r.references),
                    selected_tokens=r.tokens.selected,
                    reduction_vs_html=r.tokens.reduction_vs_html,
                    created_at=r.created_at,
                )
                for r in items[offset : offset + limit]
            ],
        )

    def latest_report(self) -> GoldReport | None:
        reports = self._reports.all()
        return max(reports, key=lambda r: r.created_at) if reports else None

    def build_report(self, documents: list[SilverDocument]) -> GoldReport:
        """Escribe documents.parquet y blocks.parquet y calcula estadisticas con Polars."""
        start = time.perf_counter()
        engine = PolarsEngine(lazy=True)
        report_id = uuid4()
        folder = self.root / "tables" / report_id.hex
        docs = engine.from_records(document_records(documents), DOCUMENT_SCHEMA)
        blocks = engine.from_records(block_records(documents), BLOCK_SCHEMA)
        engine.write(docs, folder / "documents.parquet", "parquet")
        engine.write(blocks, folder / "blocks.parquet", "parquet")
        by_domain = engine.to_records(
            engine.group_by(
                docs,
                ["domain"],
                [
                    Aggregation(column="silver_id", function="count", alias="documents"),
                    Aggregation(column="quality", function="mean", alias="mean_quality"),
                    Aggregation(column="cleaned_chars", function="sum", alias="cleaned_chars"),
                ],
            )
        )
        duplicates = Counter(
            urlsplit(d.url).hostname for d in documents if d.duplicate_status.endswith("duplicate")
        )
        quality = engine.describe(docs, ["quality"])[0].model_dump(exclude={"column"})
        report = GoldReport(
            id=report_id,
            created_at=datetime.now(UTC),
            documents=len(documents),
            unique_documents=sum(
                d.duplicate_status in {"unique", "not_compared"} for d in documents
            ),
            duplicates=sum(d.duplicate_status.endswith("duplicate") for d in documents),
            chunks=sum(len(d.blocks) for d in documents),
            domains=[
                DomainStats(
                    domain=row["domain"] or "",
                    documents=row["documents"],
                    mean_quality=round(row["mean_quality"] or 0.0, 4),
                    duplicates=duplicates.get(row["domain"], 0),
                    cleaned_chars=row["cleaned_chars"] or 0,
                )
                for row in by_domain
            ],
            quality=quality,
            block_kinds=dict(Counter(b.kind for d in documents for b in d.blocks)),
            validation_issues=dict(Counter(i for d in documents for i in d.validation_issues)),
            files={
                "documents": f"tables/{report_id.hex}/documents.parquet",
                "blocks": f"tables/{report_id.hex}/blocks.parquet",
            },
            processing_ms=round((time.perf_counter() - start) * 1000, 2),
        )
        self._reports.put(report.id, report)
        return report
