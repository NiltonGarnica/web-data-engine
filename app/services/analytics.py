"""Metricas para el panel. Lee los almacenes; con base de datos anade los fallos de extraccion."""

import statistics
from collections import Counter
from urllib.parse import urlsplit

from sqlalchemy import func, select

from app.database.catalog import Catalog
from app.database.models import ScrapingJob
from app.medallion.bronze import BronzeStore
from app.medallion.gold import GoldStore
from app.schemas.analytics import Analytics, CountItem
from app.services.search import SearchService


def _top(counter: Counter, limit: int = 20) -> list[CountItem]:
    return [CountItem(name=str(k), count=v) for k, v in counter.most_common(limit)]


def collect(
    bronze: BronzeStore, search: SearchService, gold: GoldStore, catalog: Catalog | None
) -> Analytics:
    records = [bronze.get(i) for i in bronze.ids()]
    status = Counter(r.processing_status for r in records)
    silver = search.scope(None, include_duplicates=True)
    qualities = [d.quality.score for d in silver]
    extraction = None
    if catalog is not None:
        with catalog.database.session() as session:
            rows = session.execute(
                select(ScrapingJob.status, ScrapingJob.error_code, func.count())
                .group_by(ScrapingJob.status, ScrapingJob.error_code)
            ).all()  # fmt: skip
        by_status = Counter()
        errors = Counter()
        for job_status, code, total in rows:
            by_status[job_status] += total
            if code:
                errors[code] += total
        extraction = {"jobs": dict(by_status), "errors": [e.model_dump() for e in _top(errors)]}
    return Analytics(
        documents=len(records),
        processed=status["processed"],
        pending=status["pending"],
        processing_failed=status["failed"],
        silver_documents=len(silver),
        duplicates=sum(d.duplicate_status.endswith("duplicate") for d in silver),
        domains=_top(Counter(urlsplit(r.final_url).hostname for r in records)),
        quality={
            "mean": statistics.fmean(qualities) if qualities else None,
            "median": statistics.median(qualities) if qualities else None,
            "min": min(qualities, default=None),
            "max": max(qualities, default=None),
        },
        mean_extraction_ms=statistics.fmean(r.duration_ms for r in records) if records else None,
        mean_processing_ms=statistics.fmean(d.processing_ms for d in silver) if silver else None,
        http_status=_top(Counter(r.http_status for r in records)),
        extraction=extraction,
        gold_results=len(gold.result_ids()),
    )
