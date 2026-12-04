"""Catalogo de operaciones medidas.

`prepare` queda fuera del cronometro; `run` es lo que se mide y siempre termina con un resultado
materializado: un motor lazy no puede "ganar" por no haber ejecutado su plan.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.benchmark.generator import DOMAIN_SCHEMA, SCHEMA
from app.engines.engine_interface import DataEngine
from app.engines.pandas_engine import PandasEngine
from app.engines.polars_engine import PolarsEngine
from app.schemas.benchmark import EngineName
from app.schemas.engines import Aggregation, Condition

AGGREGATIONS = [
    Aggregation(column="id", function="count", alias="rows"),
    Aggregation(column="words", function="sum", alias="words"),
    Aggregation(column="score", function="mean", alias="score"),
    Aggregation(column="url", function="n_unique", alias="urls"),
]
FILTERS = [
    Condition(column="words", op="gt", value=300),
    Condition(column="language", op="in", value=["es", "en"]),
]


def make_engine(name: EngineName) -> DataEngine:
    return {
        "pandas": lambda: PandasEngine(),
        "polars_eager": lambda: PolarsEngine(),
        "polars_lazy": lambda: PolarsEngine(lazy=True),
        "polars_streaming": lambda: PolarsEngine(lazy=True, streaming=True),
    }[name]()


@dataclass(frozen=True)
class Operation:
    run: Callable[[DataEngine, Any, Path, Path], Any]
    prepare: Callable[[DataEngine, Path], Any]
    input_file: str = "data.parquet"
    writes: str | None = None


def _nothing(engine: DataEngine, data: Path) -> None:
    return None


def _frame(engine: DataEngine, data: Path) -> Any:
    return engine.hold(engine.read(data / "data.parquet", "parquet"))


def _two(engine: DataEngine, data: Path) -> Any:
    domains = engine.read(data / "domains.parquet", "parquet", DOMAIN_SCHEMA)
    return _frame(engine, data), engine.hold(domains)


def _memory(action: Callable[[DataEngine, Any], Any]) -> Operation:
    return Operation(lambda e, f, data, out: e.materialize(action(e, f)), _frame)


def _read(fmt: str) -> Operation:
    def run(engine: DataEngine, _: Any, data: Path, out: Path) -> Any:
        return engine.materialize(engine.read(data / f"data.{fmt}", fmt, SCHEMA))

    return Operation(run, _nothing, input_file=f"data.{fmt}")


def _write(fmt: str) -> Operation:
    def run(engine: DataEngine, frame: Any, data: Path, out: Path) -> Any:
        engine.write(frame, out / f"written.{fmt}", fmt)
        return frame

    return Operation(run, _frame, writes=f"written.{fmt}")


def _pipeline(engine: DataEngine, _: Any, data: Path, out: Path) -> Any:
    """De archivo a resultado: donde el modo lazy puede usar pushdown."""
    frame = engine.read(data / "data.parquet", "parquet")
    domains = engine.read(data / "domains.parquet", "parquet", DOMAIN_SCHEMA)
    frame = engine.filter(frame, FILTERS)
    frame = engine.join(frame, domains, ["domain"])
    frame = engine.group_by(frame, ["category", "language"], AGGREGATIONS[:3])
    return engine.materialize(frame)


OPERATIONS: dict[str, Operation] = {
    "read_csv": _read("csv"),
    "read_jsonl": _read("jsonl"),
    "read_parquet": _read("parquet"),
    "filter": _memory(lambda e, f: e.filter(f, FILTERS)),
    "drop_duplicates": _memory(lambda e, f: e.drop_duplicates(f)),
    "fill_nulls": _memory(
        lambda e, f: e.fill_nulls(f, {"language": "und", "words": 0, "score": 0.0})
    ),
    "cast": _memory(lambda e, f: e.cast(f, {"raw_number": "integer"})),
    "group_by": _memory(lambda e, f: e.group_by(f, ["domain", "language"], AGGREGATIONS)),
    "sort": _memory(lambda e, f: e.sort(f, ["words", "url"])),
    "join": Operation(lambda e, f, data, out: e.materialize(e.join(f[0], f[1], ["domain"])), _two),
    "normalize": _memory(lambda e, f: e.normalize(f, ["words", "score"], "z_score")),
    "describe": Operation(lambda e, f, data, out: e.describe(f, ["words", "score"]), _frame),
    "write_csv": _write("csv"),
    "write_jsonl": _write("jsonl"),
    "write_parquet": _write("parquet"),
    "pipeline_parquet": Operation(_pipeline, _nothing),
}
