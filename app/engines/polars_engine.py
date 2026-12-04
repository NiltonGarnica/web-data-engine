"""Motor Polars. Con lazy=True construye un plan y solo lo ejecuta al pedir resultados."""

import json
from pathlib import Path

import polars as pl

from app.core.exceptions import EngineOperationError
from app.engines.engine_interface import (
    DATE_PATTERN,
    DATETIME_PATTERN,
    FLOAT_PATTERN,
    INTEGER_PATTERN,
    DataEngine,
    FileFormat,
    JoinHow,
    literal,
    temporal_columns,
    text_schema,
)
from app.schemas.engines import Aggregation, ColumnType, Condition, Record, Schema

Frame = pl.DataFrame | pl.LazyFrame
POLARS: dict[str, pl.DataType] = {
    "integer": pl.Int64(),
    "float": pl.Float64(),
    "string": pl.String(),
    "boolean": pl.Boolean(),
    "date": pl.Date(),
    "datetime": pl.Datetime("us"),
}


def _kind(dtype: pl.DataType) -> ColumnType:
    if dtype == pl.Boolean:
        return "boolean"
    if dtype.is_integer():
        return "integer"
    if dtype.is_float():
        return "float"
    if dtype == pl.String:
        return "string"
    if dtype == pl.Date:
        return "date"
    if dtype == pl.Datetime:
        return "datetime"
    raise EngineOperationError(f"Tipo no admitido: {dtype}")


def _cast_expr(name: str, source: ColumnType, target: ColumnType) -> pl.Expr:
    column = pl.col(name)
    if source == "string":
        text = column.str.strip_chars()
        if target == "boolean":
            low = text.str.to_lowercase()
            return (
                pl.when(low.is_in(["true", "1"]))
                .then(True)
                .when(low.is_in(["false", "0"]))
                .then(False)
                .otherwise(None)
                .alias(name)
            )
        pattern = {
            "integer": INTEGER_PATTERN,
            "float": FLOAT_PATTERN,
            "date": DATE_PATTERN,
            "datetime": DATETIME_PATTERN,
        }[target]
        valid = pl.when(text.str.contains(pattern)).then(text)
        if target == "date":
            return valid.str.to_date("%Y-%m-%d", strict=False).alias(name)
        if target == "datetime":
            parsed = valid.str.to_datetime("%Y-%m-%dT%H:%M:%S", strict=False, time_unit="us")
            return parsed.alias(name)
        parsed = valid.str.strip_chars_start("+").cast(POLARS[target], strict=False)
        return (parsed + 0.0 if target == "float" else parsed).alias(name)
    if source == "float" and target == "integer":
        exact = (column == column.truncate()) & (column.abs() < 1e15)
        return pl.when(exact).then(column).cast(pl.Int64).alias(name)
    return column.cast(POLARS[target]).alias(name)


class PolarsEngine(DataEngine[Frame]):
    def __init__(self, lazy: bool = False, streaming: bool = False):
        self.lazy = lazy
        self.streaming = streaming
        self.name = "polars_lazy" if lazy else "polars_eager"

    def _prepare(self, frame: Frame) -> Frame:
        """NaN pasa a nulo, -0.0 a 0.0 y los tipos se unifican a los del contrato."""
        expressions = []
        for name, dtype in frame.collect_schema().items():
            kind = _kind(dtype)
            if kind == "float":
                expressions.append(pl.col(name).cast(pl.Float64).fill_nan(None) + 0.0)
            elif dtype != POLARS[kind]:
                expressions.append(pl.col(name).cast(POLARS[kind]))
        frame = frame.lazy().with_columns(expressions) if expressions else frame.lazy()
        return frame if self.lazy else frame.collect()

    def collect(self, frame: Frame) -> pl.DataFrame:
        if isinstance(frame, pl.DataFrame):
            return frame
        try:
            return frame.collect(engine="streaming" if self.streaming else "auto")
        except pl.exceptions.PolarsError as exc:
            # En modo lazy los datos invalidos se descubren aqui, no al leer.
            raise EngineOperationError(f"Fallo al ejecutar el plan: {exc}") from exc

    def explain(self, frame: Frame, optimized: bool = True) -> str:
        """Plan de ejecucion. Solo existe en modo lazy."""
        if not isinstance(frame, pl.LazyFrame):
            raise EngineOperationError("El plan solo existe en modo lazy")
        return frame.explain(optimized=optimized)

    @staticmethod
    def threads() -> int:
        return pl.thread_pool_size()

    def materialize(self, frame: Frame) -> pl.DataFrame:
        return self.collect(frame)

    def hold(self, frame: Frame) -> Frame:
        data = self.collect(frame)
        return data.lazy() if self.lazy else data

    def row_count(self, frame: Frame) -> int:
        return self.collect(frame).height

    def schema(self, frame: Frame) -> dict[str, ColumnType]:
        return {c: _kind(t) for c, t in frame.collect_schema().items()}

    def from_records(self, records: list[Record], schema: Schema) -> Frame:
        raw = {c: POLARS[t] for c, t in text_schema(schema).items()}
        columns = {
            c: pl.Series(c, [r.get(c) for r in records], dtype=t, strict=True)
            for c, t in raw.items()
        }
        return self.cast(self._prepare(pl.DataFrame(columns)), temporal_columns(schema))

    def _text(self, frame: Frame) -> pl.DataFrame:
        data = self.collect(frame)
        layouts = {"date": "%Y-%m-%d", "datetime": "%Y-%m-%dT%H:%M:%S"}
        return data.with_columns(
            pl.col(c).dt.to_string(layouts[t]) for c, t in self.schema(data).items() if t in layouts
        )

    def to_records(self, frame: Frame) -> list[Record]:
        return self._text(frame).to_dicts()

    def _read(self, path: Path, file_format: FileFormat, schema: Schema | None) -> Frame:
        if file_format == "parquet":
            return self._prepare(pl.scan_parquet(path) if self.lazy else pl.read_parquet(path))
        assert schema is not None
        raw = {c: POLARS[t] for c, t in text_schema(schema).items()}
        if file_format == "csv":
            # El CSV no distingue "" de vacio en Pandas: ambos son nulos.
            frame = (
                pl.scan_csv(path, schema_overrides=raw)
                .select(list(raw))
                .with_columns(
                    pl.when(pl.col(c) != "").then(pl.col(c)).alias(c)
                    for c, t in raw.items()
                    if t == pl.String
                )
            )
        elif file_format == "jsonl":
            frame = pl.scan_ndjson(path, schema=raw)
        else:
            records = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(records, list):
                raise EngineOperationError("El JSON debe ser una lista de registros")
            return self.from_records(records, schema)
        return self.cast(self._prepare(frame), temporal_columns(schema))

    def _write(self, frame: Frame, path: Path, file_format: FileFormat) -> None:
        if file_format == "parquet":
            if isinstance(frame, pl.LazyFrame):
                try:
                    frame.sink_parquet(path)
                except pl.exceptions.PolarsError as exc:
                    raise EngineOperationError(f"Fallo al ejecutar el plan: {exc}") from exc
            else:
                frame.write_parquet(path)
            return
        data = self._text(frame)
        if file_format == "csv":
            data.write_csv(path)
        elif file_format == "jsonl":
            data.write_ndjson(path)
        else:
            data.write_json(path)

    def _select(self, frame, columns):
        return frame.select(columns)

    def _filter(self, frame, conditions: list[Condition], schema: Schema):
        predicates = []
        for condition in conditions:
            column, kind = pl.col(condition.column), schema[condition.column]
            match condition.op:
                case "is_null":
                    predicates.append(column.is_null())
                case "not_null":
                    predicates.append(column.is_not_null())
                case "in":
                    predicates.append(column.is_in([literal(v, kind) for v in condition.value]))
                case "contains":
                    predicates.append(column.str.contains(condition.value, literal=True))
                case op:
                    predicates.append(getattr(column, op)(literal(condition.value, kind)))
        return frame.filter(*predicates)

    def _drop_duplicates(self, frame, columns):
        return frame.unique(subset=columns, keep="first", maintain_order=True)

    def _drop_nulls(self, frame, columns):
        return frame.drop_nulls(subset=columns)

    def _fill_nulls(self, frame, values, schema):
        return frame.with_columns(
            pl.col(c).fill_null(pl.lit(literal(v, schema[c]), dtype=POLARS[schema[c]]))
            for c, v in values.items()
        )

    def _cast(self, frame, types, schema):
        if not types:
            return frame
        return frame.with_columns(_cast_expr(c, schema[c], t) for c, t in types.items())

    def _sort(self, frame, by, descending):
        return frame.sort(by, descending=descending, nulls_last=True, maintain_order=True)

    def _group_by(self, frame, keys, aggregations: list[Aggregation]):
        expressions = []
        for item in aggregations:
            column = pl.col(item.column)
            if item.function == "n_unique":
                expression = column.drop_nulls().n_unique().cast(pl.Int64)
            elif item.function == "count":
                expression = column.count().cast(pl.Int64)
            elif item.function == "std":
                expression = column.std(ddof=1)
            else:
                expression = getattr(column, item.function)()
            expressions.append(expression.alias(item.alias))
        return self._sort(frame.group_by(keys).agg(expressions), keys, False)

    def _normalize(self, frame, columns, method):
        expressions = []
        for name in columns:
            values = pl.col(name).cast(pl.Float64)
            if method == "min_max":
                offset, scale = values.min(), values.max() - values.min()
            else:
                offset, scale = values.mean(), values.std(ddof=1)
            constant = scale.is_null() | (scale == 0)
            expressions.append(
                pl.when(values.is_null())
                .then(None)
                .when(constant)
                .then(0.0)
                .otherwise((values - offset) / scale)
                .alias(name)
            )
        return frame.with_columns(expressions)

    def _join(self, left, right, on, how: JoinHow, renamed):
        return left.join(
            right.rename(renamed), on=on, how=how, maintain_order="left_right", nulls_equal=False
        )

    def _describe(self, frame, columns):
        expressions = []
        for i, name in enumerate(columns):
            values = pl.col(name).cast(pl.Float64)
            stats = {
                "count": values.count(),
                "null_count": values.null_count(),
                "mean": values.mean(),
                "std": values.std(ddof=1),
                "min": values.min(),
                "q25": values.quantile(0.25, "linear"),
                "median": values.median(),
                "q75": values.quantile(0.75, "linear"),
                "max": values.max(),
            }
            expressions += [e.alias(f"{i}:{k}") for k, e in stats.items()]
        row = self.collect(frame.select(expressions)).row(0, named=True)
        return [
            {
                "column": name,
                **{k.split(":")[1]: v for k, v in row.items() if k.startswith(f"{i}:")},
            }
            for i, name in enumerate(columns)
        ]
