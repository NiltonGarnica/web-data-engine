"""Proceso aislado: mide una operacion con un motor. Recibe y devuelve JSON."""

import gc
import json
import sys
import time
from pathlib import Path
from typing import Any

import psutil

from app.benchmark.operations import OPERATIONS, make_engine
from app.benchmark.scheduling import disable_power_throttling
from app.schemas.benchmark import WorkerResult, WorkerTask


def _peak(process: psutil.Process) -> int:
    info = process.memory_info()
    if hasattr(info, "peak_wset"):  # Windows
        return info.peak_wset
    import resource

    scale = 1 if sys.platform == "darwin" else 1024
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * scale


def run_task(task: WorkerTask) -> WorkerResult:
    operation = OPERATIONS[task.operation]
    engine = make_engine(task.engine)
    data, out = Path(task.data_directory), Path(task.output_directory)
    process = psutil.Process()
    full_speed = disable_power_throttling()
    gc.collect()
    baseline = process.memory_info().rss  # ya importadas las bibliotecas
    prepared = operation.prepare(engine, data)
    wall, cpu = [], []
    result: Any = None
    for index in range(task.warmups + task.repetitions):
        result = None
        gc.collect()
        before = process.cpu_times()
        start = time.perf_counter()
        result = operation.run(engine, prepared, data, out)
        elapsed = time.perf_counter() - start
        after = process.cpu_times()
        if index >= task.warmups:
            wall.append(elapsed * 1000)
            cpu.append((after.user + after.system - before.user - before.system) * 1000)
    peak = _peak(process)  # antes de guardar, que no forma parte de la operacion
    is_stats = isinstance(result, list)
    output_rows = len(result) if is_stats else engine.row_count(result)
    if task.save_result:
        if operation.writes:
            fmt = operation.writes.rsplit(".", 1)[1]
            from app.benchmark.generator import SCHEMA

            result = engine.read(out / operation.writes, fmt, SCHEMA)
        if is_stats:
            (out / "result.json").write_text(json.dumps([s.model_dump() for s in result]))
        else:
            engine.write(result, out / "result.parquet", "parquet")
    written = out / operation.writes if operation.writes else None
    return WorkerResult(
        full_speed=full_speed,
        wall_ms=wall,
        cpu_ms=cpu,
        baseline_rss_bytes=baseline,
        peak_rss_bytes=peak,
        input_rows=json.loads((data / "ready.json").read_text())["rows"],
        output_rows=output_rows,
        output_bytes=written.stat().st_size if written else None,
    )


if __name__ == "__main__":
    print(run_task(WorkerTask.model_validate_json(sys.stdin.read())).model_dump_json())
