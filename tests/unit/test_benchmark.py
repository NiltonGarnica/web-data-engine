import json
import sys

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest

from app.benchmark import runner
from app.benchmark.compare import compare_outputs
from app.benchmark.generator import build_table, generate
from app.benchmark.operations import OPERATIONS, make_engine
from app.benchmark.report import _cell, render
from app.benchmark.runner import (
    WorkerFailure,
    _check_equivalence,
    run_benchmark,
    run_worker,
    timing,
)
from app.benchmark.scheduling import disable_power_throttling
from app.benchmark.worker import run_task
from app.core.exceptions import BenchmarkError
from app.schemas.benchmark import (
    ENGINE_NAMES,
    BenchmarkConfig,
    BenchmarkResult,
    WorkerTask,
)


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    return generate(500, 1, tmp_path_factory.mktemp("inputs"))


def task(data, out, engine="pandas", operation="filter", **extra):
    out.mkdir(exist_ok=True)
    values = {"repetitions": 2, "warmups": 1, "save_result": True, **extra}
    return WorkerTask(
        engine=engine, operation=operation, data_directory=str(data),
        output_directory=str(out), **values,
    )  # fmt: skip


def test_generador_reproducible():
    a = build_table(1000, 7)
    assert a.equals(build_table(1000, 7)) and not a.equals(build_table(1000, 8))
    assert a.num_rows == 1000 and pc.count_distinct(a["id"]).as_py() == 900
    assert a["language"].null_count > 0 and a["id"].null_count == 0


def test_generador_no_repite_trabajo(tmp_path):
    folder = generate(10, 1, tmp_path)
    (folder / "data.csv").write_text("marca")
    assert (generate(10, 1, tmp_path) / "data.csv").read_text() == "marca"


@pytest.mark.parametrize("operation", OPERATIONS)
def test_todas_las_operaciones_son_equivalentes(operation, data, tmp_path):
    for engine in ENGINE_NAMES:
        result = run_task(task(data, tmp_path / engine, engine, operation))
        assert len(result.wall_ms) == len(result.cpu_ms) == 2
        assert all(ms > 0 for ms in result.wall_ms) and result.input_rows == 500
        assert result.peak_rss_bytes >= result.baseline_rss_bytes > 0
        if engine != ENGINE_NAMES[0]:
            assert compare_outputs(tmp_path / ENGINE_NAMES[0], tmp_path / engine) is None


def test_el_resultado_lazy_esta_materializado(data, tmp_path):
    engine = make_engine("polars_lazy")
    operation = OPERATIONS["filter"]
    result = operation.run(engine, operation.prepare(engine, data), data, tmp_path)
    assert type(result).__name__ == "DataFrame"


def test_estadisticas_de_tiempo():
    result = timing([1.0, 2.0, 3.0, 4.0, 100.0])
    assert (result.median_ms, result.min_ms, result.samples) == (3.0, 1.0, 5)
    assert result.p95_ms == pytest.approx(80.8) and result.cv > 1
    assert timing([5.0]).stdev_ms == 0


def write(folder, columns):
    folder.mkdir(exist_ok=True)
    pq.write_table(pa.table(columns), folder / "result.parquet")
    return folder


def test_comparador(tmp_path):
    base = write(tmp_path / "a", {"x": [1.0, None], "s": ["a", None]})
    close = {"x": [1.0 + 1e-12, None], "s": pa.array(["a", None], pa.large_string())}
    assert compare_outputs(base, write(tmp_path / "b", close)) is None
    for i, bad in enumerate([
        {"x": [1.1, None], "s": ["a", None]},
        {"x": [1.0, 0.0], "s": ["a", None]},
        {"x": [1.0, None], "s": ["a", "b"]},
        {"x": [1, None], "s": ["a", None]},
        {"x": [1.0], "s": ["a"]},
        {"y": [1.0, None], "s": ["a", None]},
    ]):  # fmt: skip
        assert compare_outputs(base, write(tmp_path / f"bad{i}", bad))


def test_motor_distinto_pierde_su_tiempo(tmp_path):
    write(tmp_path / "pandas", {"x": [1.0]})
    write(tmp_path / "polars_eager", {"x": [2.0]})
    measured = {
        e: BenchmarkResult(engine=e, operation="sort", size=1, status="ok", warm=timing([1.0]))
        for e in ("pandas", "polars_eager")
    }
    _check_equivalence(measured, ["pandas", "polars_eager"], tmp_path)
    assert measured["pandas"].status == "ok"
    assert measured["polars_eager"].status == "not_equivalent"
    assert measured["polars_eager"].warm is None


def test_proceso_aislado_y_fallos(data, tmp_path):
    assert run_worker(task(data, tmp_path / "ok"), 60).output_rows > 0
    with pytest.raises(WorkerFailure) as error:
        run_worker(task(tmp_path / "no-existe", tmp_path / "x"), 60)
    assert error.value.status == "error"
    with pytest.raises(WorkerFailure) as error:
        run_worker(task(data, tmp_path / "y"), 0.01)
    assert error.value.status == "timeout"


def test_limite_de_memoria(data, tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "MIN_FREE_BYTES", 10**18)
    with pytest.raises(WorkerFailure) as error:
        run_worker(task(data, tmp_path / "z"), 60)
    assert error.value.status == "memory_limit"


def test_ejecucion_completa_e_informe(tmp_path):
    config = BenchmarkConfig(
        sizes=[200, 10**12], engines=["pandas", "polars_lazy"],
        operations=["drop_duplicates", "describe"], repetitions=2, warmups=0, cold_processes=1,
    )  # fmt: skip
    report = run_benchmark(config, tmp_path)
    ok = [r for r in report.results if r.size == 200]
    assert [r.status for r in ok] == ["ok"] * 4
    assert all(r.status == "skipped" for r in report.results if r.size == 10**12)
    duplicates = ok[0]
    assert duplicates.duplicates_removed == 20 and duplicates.output_rows == 180
    assert duplicates.valid_records > 0 and duplicates.rows_per_second > 0
    saved = json.loads(next((tmp_path / "results").glob("*.json")).read_text(encoding="utf-8"))
    assert saved["id"] == str(report.id)
    text = render(report)
    assert "drop_duplicates" in text and "Omitido" in text


def test_operacion_desconocida(tmp_path):
    with pytest.raises(BenchmarkError):
        run_benchmark(BenchmarkConfig(operations=["inventada"]), tmp_path)


def test_conserva_evidencia_si_difieren(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "compare_outputs", lambda a, b: "distinto")
    config = BenchmarkConfig(
        sizes=[50], engines=["pandas", "polars_eager"], operations=["filter"],
        repetitions=2, warmups=0, cold_processes=1,
    )  # fmt: skip
    report = run_benchmark(config, tmp_path)
    result = report.results[1]
    assert result.status == "not_equivalent" and result.warm is None
    assert list((tmp_path / "evidence").rglob("result.parquet"))
    assert result.cpu_cores is None and result.min_available_bytes > 0


def test_diferencia_detallada(tmp_path):
    base = write(tmp_path / "a", {"x": [1.0, 2.0]})
    reason = compare_outputs(base, write(tmp_path / "b", {"x": [1.0, 3.0]}))
    assert "fila 1: 2.0 != 3.0" in reason


def test_marcas_de_ruido_y_memoria():
    result = BenchmarkResult(
        engine="pandas", operation="sort", size=1, status="ok",
        warm=timing([1.0, 1.0, 50.0]), min_available_bytes=1,
    )  # fmt: skip
    assert _cell(result, "warm").endswith("~!")


def test_desactiva_la_limitacion_de_energia():
    assert disable_power_throttling() is (sys.platform == "win32")
