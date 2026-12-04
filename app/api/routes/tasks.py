from uuid import UUID

from fastapi import APIRouter

from app.api.dependencies import TasksDep
from app.schemas.tasks import TaskInfo

router = APIRouter(tags=["tasks"])


@router.get("/tasks/{task_id}")
async def get_task(task_id: UUID, tasks: TasksDep) -> TaskInfo:
    return tasks.get(task_id)
