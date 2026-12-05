from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class JobInfo(BaseModel):
    id: UUID
    url: str
    domain: str | None
    status: str
    http_status: int | None
    attempts: int
    started_at: datetime
    completed_at: datetime
    error_code: str | None
    error_message: str | None
    bronze_ids: list[UUID]


class SyncReport(BaseModel):
    bronze: int = 0
    silver: int = 0
    benchmarks: int = 0
    gold: int = 0
    datasets: int = 0
    errors: list[str] = []
