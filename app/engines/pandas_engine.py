"""Motor Pandas con tipos Arrow: nulos reales y enteros que no se vuelven float."""

import json
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.json as pa_json
import pyarrow.parquet as pq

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

ARROW: dict[str, pa.DataType] = {
    "integer": pa.int64(),
    "float": pa.float64(),
    "string": pa.string(),
    "boolean": pa.bool_(),
    "date": pa.date32(),
    "datetime": pa.timestamp("us"),
}


def _kind(dtype: pa.DataType) -> ColumnType:
    if pa.types.is_boolean(dtype):
        return "boolean"
    if pa.types.is_integer(dtype):
        return "integer"
    if pa.types.is_floating(dtype):
        return "float"
    if (
        pa.types.is_string(dtype)
        or pa.types.is_large_string(dtype)
        or pa.types.is_string_view(dtype)
    ):
        return "string"
    if pa.types.is_date(dtype):
        return "date"
    if pa.types.is_timestamp(dtype):
        return "datetime"
    raise EngineOperationError(f"Tipo no admitido: {dtype}")


def _arrow(series: pd.Series) -> pa.ChunkedArray:
    array = pa.array(series.array, from_pandas=True)
    return array if isinstance(array, pa.ChunkedArray) else pa.chunked_array([array])


def _series(array: pa.ChunkedArray, index: pd.Index) -> pd.Series:
    return pd.Series(pd.arrays.ArrowExtensionArray(array), index=index)


def _canonical(array: pa.ChunkedArray) -> pa.ChunkedArray:
    """NaN pasa a nulo y -0.0 a 0.0 (Pandas no sabe ordenar columnas con ambos ceros)."""
    array = pc.if_else(pc.is_nan(array), pa.scalar(None, pa.float64()), array)
    return pc.add(array, 0.0)


def _as_float(series: pd.Series) -> pd.Series:
    """Admite enteros mayores de 2**53 (pierde precision, como cualquier float64)."""
    return _series(_arrow(series).cast(pa.float64(), safe=False), series.index)


def _iso_datetime(array: pa.ChunkedArray) -> pa.ChunkedArray:
    text = array.cast(pa.timestamp("s"), safe=False).cast(pa.string())
    return pc.replace_substring(text, pattern=" ", replacement="T")


def _parse_temporal(array: pa.ChunkedArray, kind: ColumnType) -> pa.ChunkedArray:
    """strptime de Arrow convierte 2024-02-30 en 1 de marzo: se verifica volviendo a texto."""
    pattern = DATE_PATTERN if kind == "date" else DATETIME_PATTERN
    layout = "%Y-%m-%d" if kind == "date" else "%Y-%m-%dT%H:%M:%S"
    none = pa.scalar(None, pa.string())
    valid = pc.if_else(pc.match_substring_regex(array, pattern), array, none)
    parsed = pc.strptime(valid, format=layout, unit="s", error_is_null=True).cast(ARROW[kind])
    text = parsed.cast(pa.string()) if kind == "date" else _iso_datetime(parsed)
    return pc.if_else(pc.equal(text, valid), parsed, pa.scalar(None, ARROW[kind]))


def _cast_array(array: pa.ChunkedArray, source: ColumnType, target: ColumnType) -> pa.ChunkedArray:
    if source == "string":
        array = pc.utf8_trim_whitespace(array)
        if target in {"date", "datetime"}:
            return _parse_temporal(array, target)
        if target == "boolean":
            low = pc.utf8_lower(array)
            true = pc.is_in(low, value_set=pa.array(["true", "1"]))
            known = pc.is_in(low, value_set=pa.array(["true", "1", "false", "0"]))
            return pc.if_else(known, true, pa.scalar(None, pa.bool_()))
        pattern = INTEGER_PATTERN if target == "integer" else FLOAT_PATTERN
        none = pa.scalar(None, pa.string())
        array = pc.if_else(pc.match_substring_regex(array, pattern), array, none)
        parsed = pc.utf8_ltrim(array, characters="+").cast(ARROW[target])
        return _canonical(parsed) if target == "float" else parsed
    if source == "float" and target == "integer":
        # Solo valores enteros exactos: no se truncan decimales en silencio.
        exact = pc.and_(pc.equal(array, pc.trunc(array)), pc.less(pc.abs(array), 1e15))
        return pc.if_else(exact, array, pa.scalar(None, pa.float64())).cast(pa.int64())
    if source == "datetime" and target == "date":
        return pc.floor_temporal(array, unit="day").cast(pa.date32())
    return array.cast(ARROW[target], safe=False)


class PandasEngine(DataEngine[pd.DataFrame]):
    name = "pandas"

    def materialize(self, frame: pd.DataFrame) -> pd.DataFrame:
        return frame

    def hold(self, frame: pd.DataFrame) -> pd.DataFrame:
        return frame

    def row_count(self, frame: pd.DataFrame) -> int:
        return len(frame)

    def schema(self, frame: pd.DataFrame) -> dict[str, ColumnType]:
        return {str(c): _kind(t.pyarrow_dtype) for c, t in frame.dtypes.items()}

    def _from_table(self, table: pa.Table) -> pd.DataFrame:
        columns = []
        for name in table.column_names:
            kind = _kind(table[name].type)
            array = table[name].cast(ARROW[kind])
            if kind == "float":
                array = _canonical(array)
            columns.append(array)
        return pa.table(columns, names=table.column_names).to_pandas(types_mapper=pd.ArrowDtype)

    def _to_table(self, frame: pd.DataFrame, text_dates: bool = False) -> pa.Table:
        schema, columns = self.schema(frame), []
        for name in frame.columns:
            array = _arrow(frame[name])
            if text_dates and schema[name] == "date":
                array = array.cast(pa.string())
            elif text_dates and schema[name] == "datetime":
                array = _iso_datetime(array)
            columns.append(array)
        return pa.table(columns, names=list(frame.columns))

    def from_records(self, records: list[Record], schema: Schema) -> pd.DataFrame:
        raw = pa.schema([(c, ARROW[t]) for c, t in text_schema(schema).items()])
        frame = self._from_table(pa.Table.from_pylist(records, schema=raw))
        return self.cast(frame, temporal_columns(schema))

    def to_records(self, frame: pd.DataFrame) -> list[Record]:
        return self._to_table(frame, text_dates=True).to_pylist()

    def _read(self, path: Path, file_format: FileFormat, schema: Schema | None) -> pd.DataFrame:
        if file_format == "parquet":
            return self._from_table(pq.read_table(path))
        assert schema is not None
        raw = text_schema(schema)
        if file_format == "csv":
            frame = pd.read_csv(
                path,
                usecols=list(raw),
                dtype={c: pd.ArrowDtype(ARROW[t]) for c, t in raw.items()},
                keep_default_na=False,
                na_values=[""],
                encoding="utf-8",
            )[list(raw)]
            frame = self._from_table(self._to_table(frame))
        elif file_format == "jsonl":
            options = pa_json.ParseOptions(
                explicit_schema=pa.schema([(c, ARROW[t]) for c, t in raw.items()]),
                unexpected_field_behavior="ignore",
            )
            table = pa_json.read_json(path, parse_options=options)
            frame = self._from_table(table.select(list(raw)))
        else:
            records = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(records, list):
                raise EngineOperationError("El JSON debe ser una lista de registros")
            return self.from_records(records, schema)
        return self.cast(frame, temporal_columns(schema))

    def _write(self, frame: pd.DataFrame, path: Path, file_format: FileFormat) -> None:
        if file_format == "parquet":
            pq.write_table(self._to_table(frame), path)
            return
        table = self._to_table(frame, text_dates=True)
        if file_format == "csv":
            for i, name in enumerate(table.column_names):
                if pa.types.is_boolean(table[name].type):
                    table = table.set_column(i, name, table[name].cast(pa.string()))
            table.to_pandas(types_mapper=pd.ArrowDtype).to_csv(
                path, index=False, encoding="utf-8", lineterminator="\n"
            )
            return
        records = table.to_pylist()
        with path.open("w", encoding="utf-8", newline="\n") as file:
            if file_format == "json":
                json.dump(records, file, ensure_ascii=False, allow_nan=False)
            else:
                for record in records:
                    file.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")

    def _select(self, frame, columns):
        return frame[columns]

    def _filter(self, frame, conditions: list[Condition], schema: Schema):
        mask = pd.Series(True, index=frame.index)
        for condition in conditions:
            column, kind = frame[condition.column], schema[condition.column]
            match condition.op:
                case "is_null":
                    current = column.isna()
                case "not_null":
                    current = column.notna()
                case "in":
                    current = column.isin([literal(v, kind) for v in condition.value])
                case "contains":
                    current = column.str.contains(condition.value, regex=False)
                case op:
                    current = getattr(column, op)(literal(condition.value, kind))
            mask &= current.fillna(False).astype(bool)
        return frame[mask].reset_index(drop=True)

    def _drop_duplicates(self, frame, columns):
        return frame.drop_duplicates(subset=columns, keep="first", ignore_index=True)

    def _drop_nulls(self, frame, columns):
        return frame.dropna(subset=columns).reset_index(drop=True)

    def _fill_nulls(self, frame, values, schema):
        return frame.fillna({c: literal(v, schema[c]) for c, v in values.items()})

    def _cast(self, frame, types, schema):
        if not types:
            return frame
        return frame.assign(
            **{
                c: _series(_cast_array(_arrow(frame[c]), schema[c], t), frame.index)
                for c, t in types.items()
            }
        )

    def _sort(self, frame, by, descending):
        return frame.sort_values(
            by, ascending=not descending, kind="stable", na_position="last", ignore_index=True
        )

    def _group_by(self, frame, keys, aggregations: list[Aggregation]):
        grouped = frame.groupby(keys, dropna=False, sort=False, observed=True)
        result = grouped.agg(
            **{
                a.alias: (a.column, "nunique" if a.function == "n_unique" else a.function)
                for a in aggregations
            }
        ).reset_index()
        schema = self.schema(frame)
        for item in aggregations:
            kind = schema[item.column]
            if item.function in {"count", "n_unique"}:
                kind = "integer"
            elif item.function in {"mean", "std", "median"}:
                kind = "float"
            result[item.alias] = _series(_arrow(result[item.alias]).cast(ARROW[kind]), result.index)
        return self._sort(result, keys, False)

    def _normalize(self, frame, columns, method):
        new = {}
        for name in columns:
            values = _as_float(frame[name])
            if method == "min_max":
                offset, scale = values.min(), values.max() - values.min()
            else:
                offset, scale = values.mean(), values.std(ddof=1)
            if pd.isna(scale) or scale == 0:
                new[name] = values.where(values.isna(), 0.0)
            else:
                new[name] = (values - offset) / scale
        return frame.assign(**new)

    def _join(self, left, right, on, how: JoinHow, renamed):
        # Pandas empareja nulo con nulo; se excluyen esas filas del lado derecho.
        valid = right.rename(columns=renamed).dropna(subset=on)
        return left.merge(valid, on=on, how=how, sort=False)

    def _describe(self, frame, columns):
        rows = []
        for name in columns:
            values = _as_float(frame[name])
            stats = {
                "mean": values.mean(),
                "std": values.std(ddof=1),
                "min": values.min(),
                "q25": values.quantile(0.25),
                "median": values.median(),
                "q75": values.quantile(0.75),
                "max": values.max(),
            }
            rows.append(
                {
                    "column": name,
                    "count": int(values.count()),
                    "null_count": int(values.isna().sum()),
                    **{k: None if pd.isna(v) else float(v) for k, v in stats.items()},
                }
            )
        return rows
