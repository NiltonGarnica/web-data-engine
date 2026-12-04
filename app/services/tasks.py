"""Trabajos en segundo plano dentro del proceso.

Las operaciones largas devuelven 202 con un identificador y se consultan en /tasks/{id}. No hace
falta Redis ni Celery mientras haya un solo proceso de servidor (la deduplicacion ya lo exige).
"""

import asyncio
import logging
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.core.exceptions import BusyError, DocumentNotFoundError, EngineError
from app.schemas.tasks import TaskInfo

logger = logging.getLogger(__name__)
Work = Callable[[Callable[[str], None]], Awaitable[object]]


class TaskManager:
    def __init__(self, max_running: int = 2, keep: int = 200):
        self._tasks: OrderedDict[UUID, TaskInfo] = OrderedDict()
        self._handles: dict[UUID, asyncio.Task] = {}
        self._slots = asyncio.Semaphore(max_running)
        self._exclusive: set[str] = set()
        self._keep = keep

    def submit(self, kind: str, work: Work, exclusive: bool = False) -> TaskInfo:
        """`exclusive`: solo uno de ese tipo a la vez (p. ej. benchmarks, que ocupan el equipo)."""
        if exclusive and kind in self._exclusive:
            raise BusyError(f"Ya hay un trabajo {kind} en curso")
        info = TaskInfo(id=uuid4(), kind=kind, status="queued", created_at=datetime.now(UTC))
        self._tasks[info.id] = info
        if exclusive:
            self._exclusive.add(kind)
        self._handles[info.id] = asyncio.create_task(self._run(info, work, exclusive))
        self._forget_old()
        return info

    async def _run(self, info: TaskInfo, work: Work, exclusive: bool) -> None:
        try:
            async with self._slots:
                info.status, info.started_at = "running", datetime.now(UTC)
                info.result = _plain(await work(info.progress.append))
                info.status = "succeeded"
        except EngineError as exc:
            info.status, info.error = "failed", {"code": exc.code, "message": str(exc)}
        except Exception:
            logger.exception("fallo inesperado en un trabajo")
            info.status, info.error = "failed", {"code": "internal_error", "message": "Error"}
        finally:
            info.finished_at = datetime.now(UTC)
            self._handles.pop(info.id, None)
            if exclusive:
                self._exclusive.discard(info.kind)

    def get(self, task_id: UUID) -> TaskInfo:
        if task_id not in self._tasks:
            raise DocumentNotFoundError(f"No existe el trabajo {task_id} (o ya se descarto)")
        return self._tasks[task_id]

    def _forget_old(self) -> None:
        finished = [i for i, t in self._tasks.items() if t.finished_at is not None]
        for task_id in finished[: max(0, len(self._tasks) - self._keep)]:
            del self._tasks[task_id]

    async def close(self) -> None:
        for handle in list(self._handles.values()):
            handle.cancel()
        await asyncio.gather(*self._handles.values(), return_exceptions=True)


def _plain(value: object) -> object:
    """Resultados serializables a JSON."""
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value
