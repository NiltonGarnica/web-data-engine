import asyncio
import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field, field_validator

from app.api.dependencies import TasksDep
from app.benchmark.runner import run_benchmark
from app.core.exceptions import DocumentNotFoundError
from app.schemas.benchmark import BenchmarkConfig, BenchmarkReport
from app.schemas.tasks import TaskInfo

router = APIRouter(prefix="/benchmark", tags=["benchmark"])
MAX_API_SIZE = 1_000_000


class BenchmarkRequest(BenchmarkConfig):
    @field_validator("sizes")
    @classmethod
    def _limit(cls, sizes: list[int]) -> list[int]:
        if max(sizes) > MAX_API_SIZE:
            raise ValueError(f"Desde la API, como maximo {MAX_API_SIZE} registros")
        return sizes


class ReportSummary(BaseModel):
    id: UUID
    started_at: str
    finished_at: str
    sizes: list[int]
    results: int
    statuses: dict[str, int] = Field(description="Cuantas mediciones hubo de cada estado")


def _folder(request: Request):
    return request.app.state.settings.data_directory / "benchmarks"


@router.post("", status_code=202)
async def start_benchmark(body: BenchmarkRequest, request: Request, tasks: TasksDep) -> TaskInfo:
    """Puede tardar minutos y ocupa el equipo: solo uno a la vez."""
    root = _folder(request)
    config = BenchmarkConfig.model_validate(body.model_dump())

    async def work(progress):
        return await asyncio.to_thread(run_benchmark, config, root, progress)

    return tasks.submit("benchmark", work, exclusive=True)


def _reports(folder) -> list[BenchmarkReport]:
    found = []
    for path in sorted((folder / "results").glob("*.json"), reverse=True):
        try:
            found.append(BenchmarkReport.model_validate(json.loads(path.read_text("utf-8"))))
        except ValueError:
            continue  # un informe ilegible no impide listar los demas
    return found


@router.get("/results")
async def list_results(
    request: Request, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[ReportSummary]:
    reports = await asyncio.to_thread(_reports, _folder(request))
    summaries = []
    for report in reports[:limit]:
        statuses: dict[str, int] = {}
        for result in report.results:
            statuses[result.status] = statuses.get(result.status, 0) + 1
        summaries.append(
            ReportSummary(
                id=report.id,
                started_at=report.started_at.isoformat(),
                finished_at=report.finished_at.isoformat(),
                sizes=report.config.sizes,
                results=len(report.results),
                statuses=statuses,
            )
        )
    return summaries


@router.get("/results/{report_id}")
async def get_result(report_id: UUID, request: Request) -> BenchmarkReport:
    for report in await asyncio.to_thread(_reports, _folder(request)):
        if report.id == report_id:
            return report
    raise DocumentNotFoundError(f"No existe el informe {report_id}")
