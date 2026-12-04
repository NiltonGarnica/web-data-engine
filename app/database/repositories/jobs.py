from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.core.exceptions import DocumentNotFoundError
from app.database.models import ScrapingJob
from app.database.repositories.sources import source_id
from app.database.text import clean_text
from app.schemas.jobs import JobInfo
from app.schemas.scraping import ScrapeResult


def add_job(session: Session, result: ScrapeResult) -> UUID:
    job = ScrapingJob(
        id=uuid4(),
        source_id=source_id(session, result.url),
        url=clean_text(result.url),
        status=result.status,
        http_status=result.http_status,
        attempts=result.attempts,
        started_at=result.started_at,
        completed_at=result.started_at + timedelta(milliseconds=result.duration_ms),
        error_code=result.error.code if result.error else None,
        error_message=clean_text(result.error.message) if result.error else None,
    )
    session.add(job)
    session.flush()
    return job.id


def get_job(session: Session, job_id: UUID) -> JobInfo:
    job = session.get(ScrapingJob, job_id)
    if job is None:
        raise DocumentNotFoundError(f"No existe el trabajo {job_id}")
    return JobInfo(
        id=job.id,
        url=job.url,
        domain=job.source.domain if job.source else None,
        status=job.status,
        http_status=job.http_status,
        attempts=job.attempts,
        started_at=job.started_at,
        completed_at=job.completed_at,
        error_code=job.error_code,
        error_message=job.error_message,
        bronze_ids=[d.id for d in job.documents],
    )
