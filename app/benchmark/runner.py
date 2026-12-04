"""Ejecuta las mediciones en procesos aislados y compara resultados antes de publicarlos."""

import logging
import platform
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

import numpy as np
import psutil
import pyarrow.compute as pc
import pyarrow.parquet as pq

from app.benchmark.compare import compare_outputs
from app.benchmark.generator import generate
from app.benchmark.operations import OPERATIONS
from app.core.exceptions import BenchmarkError
from app.engines.polars_engine import PolarsEngine
from app.schemas.benchmark import (
    BenchmarkConfig,
    BenchmarkReport,
    BenchmarkResult,
    EngineName,
    Environment,
    Timing,
    WorkerResult,
    WorkerTask,
)

logger = logging.getLogger(__name__)

PROJECT = Path(__file__).resolve().parents[2]
MIN_FREE_BYTES = 1_000_000_000
# Estimacion prudente del pico por fila, usada solo para decidir si se intenta un tamano.
BYTES_PER_ROW = 1_500
# El contador de CPU de Windows avanza cada 15,6 ms: por debajo no es fiable.
MIN_CPU_WALL_MS = 1_000


def timing(samples: list[float]) -> Timing:
    mean = statistics.fmean(samples)
    stdev = statistics.stdev(samples) if len(samples) > 1 else 0.0
    return Timing(
        samples=len(samples),
        median_ms=statistics.median(samples),
        p95_ms=float(np.percentile(samples, 95)),
        min_ms=min(samples),
        stdev_ms=stdev,
        cv=stdev / mean if mean else 0.0,
    )


def default_repetitions(size: int) -> int:
    if size <= 10_000:
        return 30
    if size <= 100_000:
        return 15
    return 7 if size <= 1_000_000 else 5


def environment() -> Environment:
    memory = psutil.virtual_memory()
    return Environment(
        python=platform.python_version(),
        platform=platform.platform(),
        cpu_logical=psutil.cpu_count() or 1,
        cpu_physical=psutil.cpu_count(logical=False),
        memory_total_bytes=memory.total,
        memory_available_bytes=memory.available,
        versions={p: version(p) for p in ("pandas", "polars", "pyarrow", "numpy")},
        polars_threads=PolarsEngine.threads(),
    )


class WorkerFailure(Exception):
    def __init__(self, status: str, detail: str):
        super().__init__(detail)
        self.status = status


def run_worker(task: WorkerTask, timeout: float, memory: list[int] | None = None) -> WorkerResult:
    """`memory` recibe las lecturas de memoria libre del sistema."""
    with (
        tempfile.TemporaryFile("w+", encoding="utf-8") as out,
        tempfile.TemporaryFile("w+", encoding="utf-8") as err,
    ):
        process = subprocess.Popen(
            [sys.executable, "-W", "ignore", "-m", "app.benchmark.worker"],
            stdin=subprocess.PIPE,
            stdout=out,
            stderr=err,
            cwd=PROJECT,
            text=True,
            encoding="utf-8",
        )
        try:
            assert process.stdin is not None
            process.stdin.write(task.model_dump_json())
            process.stdin.close()
            deadline = time.monotonic() + timeout
            while True:
                try:
                    process.wait(0.1)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if time.monotonic() > deadline:
                    raise WorkerFailure("timeout", f"Supero {timeout} s")
                # Evita que el sistema empiece a paginar y falsee todo lo demas.
                available = psutil.virtual_memory().available
                if memory is not None:
                    memory.append(available)
                if available < MIN_FREE_BYTES:
                    raise WorkerFailure("memory_limit", "Memoria libre del sistema insuficiente")
        except OSError as exc:
            raise WorkerFailure("error", f"El proceso no acepto la tarea: {exc}") from exc
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        out.seek(0)
        err.seek(0)
        if process.returncode != 0:
            lines = err.read().strip().splitlines()
            raise WorkerFailure("error", (lines[-1] if lines else "sin detalle")[:500])
        return WorkerResult.model_validate_json(out.read())


def measure(
    engine: EngineName, operation: str, size: int, data: Path, out: Path, config: BenchmarkConfig
) -> BenchmarkResult:
    base = {"engine": engine, "operation": operation, "size": size}
    out.mkdir(parents=True)
    task = WorkerTask(
        engine=engine,
        operation=operation,
        data_directory=str(data),
        output_directory=str(out),
        repetitions=config.repetitions or default_repetitions(size),
        warmups=config.warmups,
        save_result=True,
    )
    memory: list[int] = []
    try:
        cold_task = task.model_copy(update={"repetitions": 1, "warmups": 0, "save_result": False})
        cold = [
            run_worker(cold_task, config.timeout_seconds, memory)
            for _ in range(config.cold_processes)
        ]
        warm = run_worker(task, config.timeout_seconds, memory)
    except WorkerFailure as exc:
        return BenchmarkResult(
            **base,
            status=exc.status,
            detail=str(exc),
            min_available_bytes=min(memory, default=None),
        )
    warm_timing = timing(warm.wall_ms)
    total_wall = sum(warm.wall_ms)
    return BenchmarkResult(
        **base,
        status="ok",
        full_speed=warm.full_speed,
        warm=warm_timing,
        cold=timing([c.wall_ms[0] for c in cold]),
        cpu_cores=sum(warm.cpu_ms) / total_wall if total_wall >= MIN_CPU_WALL_MS else None,
        min_available_bytes=min(memory, default=None),
        baseline_rss_bytes=int(statistics.median(c.baseline_rss_bytes for c in cold)),
        # Pico de procesos de una sola ejecucion: repetir acumularia fragmentacion.
        peak_rss_bytes=max(c.peak_rss_bytes for c in cold),
        rows_per_second=warm.input_rows / (warm_timing.median_ms / 1000),
        input_rows=warm.input_rows,
        output_rows=warm.output_rows,
        input_bytes=(data / OPERATIONS[operation].input_file).stat().st_size,
        output_bytes=warm.output_bytes,
        duplicates_removed=(
            warm.input_rows - warm.output_rows if operation == "drop_duplicates" else None
        ),
    )


def valid_rows(data: Path) -> int:
    """Registros con `valid` verdadero y sin nulos."""
    table = pq.read_table(data / "data.parquet")
    mask = table["valid"]
    for name in table.column_names:
        mask = pc.and_(mask, pc.is_valid(table[name]))
    return pc.sum(mask).as_py() or 0


def run_benchmark(
    config: BenchmarkConfig, root: Path, progress: Callable[[str], None] = logger.info
) -> BenchmarkReport:
    names = config.operations or list(OPERATIONS)
    unknown = [n for n in names if n not in OPERATIONS]
    if unknown:
        raise BenchmarkError(f"Operaciones desconocidas: {unknown}")
    started = datetime.now(UTC)
    env = environment()
    order = random.Random(config.seed)
    results: list[BenchmarkResult] = []
    for size in sorted(config.sizes):
        if size * BYTES_PER_ROW + MIN_FREE_BYTES > psutil.virtual_memory().available:
            progress(f"{size}: omitido por memoria insuficiente")
            results += [
                BenchmarkResult(
                    engine=e,
                    operation=n,
                    size=size,
                    status="skipped",
                    detail="Memoria libre insuficiente",
                )
                for n in names
                for e in config.engines
            ]
            continue
        data = generate(size, config.seed, root / "inputs")
        valid = valid_rows(data)
        for name in names:
            # Orden aleatorio para que calor o carga del equipo no perjudiquen siempre al mismo.
            engines = list(config.engines)
            order.shuffle(engines)
            work = Path(tempfile.mkdtemp(prefix="wde-bench-"))
            try:
                measured = {e: measure(e, name, size, data, work / e, config) for e in engines}
                _check_equivalence(measured, config.engines, work)
                if any(r.status == "not_equivalent" for r in measured.values()):
                    _keep_evidence(
                        measured, work, root / "evidence" / f"{size}-{name}-{uuid4().hex[:8]}"
                    )
            finally:
                shutil.rmtree(work, ignore_errors=True)
            for engine in config.engines:
                result = measured[engine]
                result.valid_records = valid
                results.append(result)
            progress(
                f"{size} {name}: "
                + ", ".join(
                    f"{e}={r.warm.median_ms:.1f}ms" if r.warm else f"{e}={r.status}"
                    for e, r in measured.items()
                )
            )
    report = BenchmarkReport(
        id=uuid4(),
        started_at=started,
        finished_at=datetime.now(UTC),
        config=config,
        environment=env,
        results=results,
    )
    target = root / "results" / f"{started:%Y%m%d-%H%M%S}-{report.id.hex[:8]}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return report


def _keep_evidence(measured: dict[EngineName, BenchmarkResult], work: Path, target: Path) -> None:
    shutil.copytree(work, target)
    for result in measured.values():
        result.evidence = str(target)


def _check_equivalence(
    measured: dict[EngineName, BenchmarkResult], engines: list[EngineName], work: Path
) -> None:
    """Si un motor difiere, se retira su tiempo: compararlo no tendria sentido."""
    valid = [e for e in engines if measured[e].status == "ok"]
    for engine in valid[1:]:
        reason = compare_outputs(work / valid[0], work / engine)
        if reason:
            result = measured[engine]
            result.status = "not_equivalent"
            result.detail = f"Difiere de {valid[0]}: {reason}"
            result.warm = result.cold = result.rows_per_second = None
