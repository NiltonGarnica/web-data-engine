from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

EngineName = Literal["pandas", "polars_eager", "polars_lazy", "polars_streaming"]
ENGINE_NAMES: tuple[EngineName, ...] = (
    "pandas",
    "polars_eager",
    "polars_lazy",
    "polars_streaming",
)


class BenchmarkConfig(BaseModel):
    sizes: list[int] = Field([1_000, 10_000, 100_000], min_length=1)
    engines: list[EngineName] = Field(list(ENGINE_NAMES), min_length=1)
    operations: list[str] | None = Field(None, description="Todas si se omite")
    repetitions: int | None = Field(None, ge=2, description="Segun el tamano si se omite")
    warmups: int = Field(2, ge=0)
    cold_processes: int = Field(3, ge=1)
    timeout_seconds: float = Field(600, gt=0)
    seed: int = 42


class WorkerTask(BaseModel):
    engine: EngineName
    operation: str
    data_directory: str
    output_directory: str
    repetitions: int
    warmups: int
    save_result: bool = False


class WorkerResult(BaseModel):
    """Lo que mide un proceso aislado."""

    full_speed: bool = Field(description="Se desactivo la limitacion de energia de Windows")
    wall_ms: list[float]
    cpu_ms: list[float]
    baseline_rss_bytes: int
    peak_rss_bytes: int
    input_rows: int
    output_rows: int
    output_bytes: int | None = None


class Timing(BaseModel):
    samples: int
    median_ms: float
    p95_ms: float
    min_ms: float
    stdev_ms: float
    cv: float = Field(description="Desviacion / media")


class BenchmarkResult(BaseModel):
    engine: EngineName
    operation: str
    size: int
    status: Literal["ok", "error", "timeout", "memory_limit", "not_equivalent", "skipped"]
    detail: str | None = None
    warm: Timing | None = None
    cold: Timing | None = None
    cpu_cores: float | None = Field(
        None, description="CPU usada / tiempo real; nulo si el tiempo medido no basta"
    )
    baseline_rss_bytes: int | None = None
    peak_rss_bytes: int | None = None
    full_speed: bool | None = None
    min_available_bytes: int | None = Field(
        None, description="Menor memoria libre del sistema durante la medicion"
    )
    evidence: str | None = Field(None, description="Carpeta conservada si hubo diferencias")
    rows_per_second: float | None = None
    input_rows: int | None = None
    output_rows: int | None = None
    input_bytes: int | None = None
    output_bytes: int | None = None
    valid_records: int | None = None
    duplicates_removed: int | None = None


class Environment(BaseModel):
    python: str
    platform: str
    cpu_logical: int
    cpu_physical: int | None
    memory_total_bytes: int
    memory_available_bytes: int
    versions: dict[str, str]
    polars_threads: int


class BenchmarkReport(BaseModel):
    id: UUID
    started_at: datetime
    finished_at: datetime
    config: BenchmarkConfig
    environment: Environment
    results: list[BenchmarkResult]
