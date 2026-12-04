from uuid import NAMESPACE_OID, uuid5

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.database.models import BenchmarkRun
from app.schemas.benchmark import BenchmarkReport


def save_report(session: Session, report: BenchmarkReport) -> None:
    """Idempotente. Los detalles completos van en metadata."""
    rows = [
        {
            "id": uuid5(NAMESPACE_OID, f"{report.id}:{r.engine}:{r.operation}:{r.size}"),
            "report_id": report.id,
            "engine": r.engine,
            "operation": r.operation,
            "dataset_size": r.size,
            "status": r.status,
            "execution_time_ms": r.warm.median_ms if r.warm else None,
            "peak_memory_bytes": r.peak_rss_bytes,
            "throughput": r.rows_per_second,
            "meta": {
                "result": r.model_dump(mode="json", exclude={"engine", "operation", "size"}),
                "environment": report.environment.model_dump(mode="json"),
            },
            "created_at": report.started_at,
        }
        for r in report.results
    ]
    if rows:
        session.execute(insert(BenchmarkRun).on_conflict_do_nothing(), rows)
