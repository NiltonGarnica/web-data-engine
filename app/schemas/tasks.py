from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

TaskStatus = Literal["queued", "running", "succeeded", "failed"]


class TaskInfo(BaseModel):
    """Trabajo en segundo plano. Vive en memoria: se pierde al reiniciar el servidor."""

    id: UUID
    kind: str
    status: TaskStatus
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    progress: list[str] = []
    result: Any = None
    error: dict | None = None
