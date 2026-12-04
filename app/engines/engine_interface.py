"""Contrato comun de los motores.

Los metodos publicos validan; los que empiezan por `_` son propios de cada motor. Asi una
operacion invalida falla igual en todos y las diferencias quedan en un solo lugar.

Reglas: NaN se trata como nulo y -0.0 como 0.0; los formatos de texto exigen esquema (inferir
tipos da resultados distintos en cada motor); en CSV la cadena vacia es nula.
"""

from abc import ABC, abstractmethod
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from app.core.exceptions import EngineOperationError
from app.schemas.engines import (
    Aggregation,
    Cast,
    ColumnStats,
    ColumnType,
    Condition,
    DropDuplicates,
    DropNulls,
    FillNulls,
    Filter,
    GroupBy,
    Normalize,
    Operation,
    PipelineSpec,
    Record,
    Schema,
    Select,
    Sort,
)

NUMERIC = {"integer", "float"}
TEMPORAL = {"date", "datetime"}
NUMERIC_AGGREGATIONS = {"sum", "mean", "std", "median"}
INTEGER_PATTERN = r"^[+-]?[0-9]{1,18}$"
FLOAT_PATTERN = r"^[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]{1,2})?$"
DATE_PATTERN = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
DATETIME_PATTERN = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}$"
_CASTS: dict[str, set[str]] = {
    "string": {"integer", "float", "boolean", "date", "datetime", "string"},
    "integer": {"integer", "float", "string"},
    # float -> string se excluye: cada motor lo escribe de forma distinta.
    "float": {"float", "integer"},
    "boolean": {"boolean", "integer"},
    "date": {"date", "string"},
    "datetime": {"datetime", "date"},
}
FileFormat = Literal["csv", "json", "jsonl", "parquet"]
JoinHow = Literal["inner", "left"]


class DataEngine[F](ABC):
    name: str

    def read(
        self,
        path: Path,
        file_format: FileFormat,
        schema: Schema | None = None,
        columns: list[str] | None = None,
    ) -> F:
        if not Path(path).is_file():
            raise EngineOperationError(f"No existe el archivo {Path(path).name}")
        if file_format != "parquet" and not schema:
            raise EngineOperationError(f"El formato {file_format} necesita un esquema")
        try:
            frame = self._read(Path(path), file_format, schema)
            if file_format == "parquet" and schema and self.schema(frame) != schema:
                raise EngineOperationError("El archivo no coincide con el esquema")
        except EngineOperationError:
            raise
        except Exception as exc:
            raise EngineOperationError(f"No se pudo leer {file_format}: {exc}") from exc
        return self.select(frame, columns) if columns else frame

    def write(self, frame: F, path: Path, file_format: FileFormat) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        try:
            self._write(frame, Path(path), file_format)
        except OSError as exc:
            raise EngineOperationError(f"No se pudo escribir: {type(exc).__name__}") from exc

    def select(self, frame: F, columns: list[str]) -> F:
        self._require(frame, columns)
        return self._select(frame, columns)

    def filter(self, frame: F, conditions: list[Condition]) -> F:
        schema = self.schema(frame)
        self._require(frame, [c.column for c in conditions], schema)
        for condition in conditions:
            _check_condition(condition, schema[condition.column])
        return self._filter(frame, conditions, schema)

    def drop_duplicates(self, frame: F, columns: list[str] | None = None) -> F:
        self._require(frame, columns or [])
        return self._drop_duplicates(frame, columns)

    def drop_nulls(self, frame: F, columns: list[str] | None = None) -> F:
        self._require(frame, columns or [])
        return self._drop_nulls(frame, columns)

    def fill_nulls(self, frame: F, values: dict) -> F:
        schema = self.schema(frame)
        self._require(frame, list(values), schema)
        for column, value in values.items():
            _check_value(value, schema[column], column)
        return self._fill_nulls(frame, values, schema)

    def cast(self, frame: F, types: Schema) -> F:
        schema = self.schema(frame)
        self._require(frame, list(types), schema)
        for column, target in types.items():
            if target not in _CASTS[schema[column]]:
                raise EngineOperationError(
                    f"Conversion no admitida en {column}: {schema[column]} -> {target}"
                )
        return self._cast(frame, {c: t for c, t in types.items() if t != schema[c]}, schema)

    def sort(self, frame: F, by: list[str], descending: bool = False) -> F:
        self._require(frame, by)
        return self._sort(frame, by, descending)

    def group_by(self, frame: F, keys: list[str], aggregations: list[Aggregation]) -> F:
        schema = self.schema(frame)
        self._require(frame, keys + [a.column for a in aggregations], schema)
        names = keys + [a.alias for a in aggregations]
        if len(set(names)) != len(names):
            raise EngineOperationError("Nombres repetidos en la agrupacion")
        for item in aggregations:
            if item.function in NUMERIC_AGGREGATIONS and schema[item.column] not in NUMERIC:
                raise EngineOperationError(f"{item.function} exige columna numerica")
        return self._group_by(frame, keys, aggregations)

    def normalize(self, frame: F, columns: list[str], method: str = "min_max") -> F:
        self._require_numeric(frame, columns)
        return self._normalize(frame, columns, method)

    def join(self, left: F, right: F, on: list[str], how: JoinHow = "inner") -> F:
        """Nulo no coincide con nulo. Orden: filas izquierdas y, dentro, derechas."""
        left_schema, right_schema = self.schema(left), self.schema(right)
        self._require(left, on, left_schema)
        self._require(right, on, right_schema)
        if not on or any(left_schema[c] != right_schema[c] for c in on):
            raise EngineOperationError("Las claves deben existir y tener el mismo tipo")
        renamed = {c: f"{c}_right" for c in right_schema if c in left_schema and c not in on}
        if set(renamed.values()) & (set(left_schema) | set(right_schema)):
            raise EngineOperationError("El sufijo _right produce nombres repetidos")
        return self._join(left, right, on, how, renamed)

    def describe(self, frame: F, columns: list[str]) -> list[ColumnStats]:
        self._require_numeric(frame, columns)
        return [ColumnStats(**row) for row in self._describe(frame, columns)]

    def run(self, frame: F, spec: PipelineSpec) -> F:
        for operation in spec.operations:
            frame = self.apply(frame, operation)
        return frame

    def apply(self, frame: F, operation: Operation) -> F:
        match operation:
            case Select():
                return self.select(frame, operation.columns)
            case Filter():
                return self.filter(frame, operation.conditions)
            case DropDuplicates():
                return self.drop_duplicates(frame, operation.columns)
            case DropNulls():
                return self.drop_nulls(frame, operation.columns)
            case FillNulls():
                return self.fill_nulls(frame, operation.values)
            case Cast():
                return self.cast(frame, operation.types)
            case Sort():
                return self.sort(frame, operation.by, operation.descending)
            case GroupBy():
                return self.group_by(frame, operation.keys, operation.aggregations)
            case Normalize():
                return self.normalize(frame, operation.columns, operation.method)
        raise EngineOperationError("Operacion desconocida")

    def _require(self, frame: F, columns: list[str], schema: Schema | None = None) -> None:
        if len(set(columns)) != len(columns) and schema is None:
            raise EngineOperationError("Columnas repetidas")
        known = schema or self.schema(frame)
        missing = [c for c in columns if c not in known]
        if missing:
            raise EngineOperationError(f"Columnas inexistentes: {missing}")

    def _require_numeric(self, frame: F, columns: list[str]) -> None:
        self._require(frame, columns)
        schema = self.schema(frame)
        wrong = [c for c in columns if schema[c] not in NUMERIC]
        if wrong:
            raise EngineOperationError(f"Se esperaban columnas numericas: {wrong}")

    # --- propio de cada motor ---

    @abstractmethod
    def materialize(self, frame: F) -> F:
        """Ejecuta lo pendiente y devuelve datos en memoria."""

    @abstractmethod
    def hold(self, frame: F) -> F:
        """Datos ya en memoria, en la forma que el motor usa para operar."""

    @abstractmethod
    def row_count(self, frame: F) -> int: ...

    @abstractmethod
    def schema(self, frame: F) -> dict[str, ColumnType]: ...

    @abstractmethod
    def from_records(self, records: list[Record], schema: Schema) -> F:
        """Fechas como texto ISO."""

    @abstractmethod
    def to_records(self, frame: F) -> list[Record]:
        """Fechas como texto ISO y nulos como None."""

    @abstractmethod
    def _read(self, path: Path, file_format: FileFormat, schema: Schema | None) -> F: ...

    @abstractmethod
    def _write(self, frame: F, path: Path, file_format: FileFormat) -> None: ...

    @abstractmethod
    def _select(self, frame: F, columns: list[str]) -> F: ...

    @abstractmethod
    def _filter(self, frame: F, conditions: list[Condition], schema: Schema) -> F: ...

    @abstractmethod
    def _drop_duplicates(self, frame: F, columns: list[str] | None) -> F: ...

    @abstractmethod
    def _drop_nulls(self, frame: F, columns: list[str] | None) -> F: ...

    @abstractmethod
    def _fill_nulls(self, frame: F, values: dict, schema: Schema) -> F: ...

    @abstractmethod
    def _cast(self, frame: F, types: Schema, schema: Schema) -> F: ...

    @abstractmethod
    def _sort(self, frame: F, by: list[str], descending: bool) -> F: ...

    @abstractmethod
    def _group_by(self, frame: F, keys: list[str], aggregations: list[Aggregation]) -> F: ...

    @abstractmethod
    def _normalize(self, frame: F, columns: list[str], method: str) -> F: ...

    @abstractmethod
    def _join(self, left: F, right: F, on: list[str], how: JoinHow, renamed: dict) -> F: ...

    @abstractmethod
    def _describe(self, frame: F, columns: list[str]) -> list[dict]: ...


def text_schema(schema: Schema) -> Schema:
    """Las fechas se leen como texto y se convierten despues con la misma regla."""
    return {c: "string" if t in TEMPORAL else t for c, t in schema.items()}


def temporal_columns(schema: Schema) -> Schema:
    return {c: t for c, t in schema.items() if t in TEMPORAL}


def literal(value, kind: ColumnType):
    """Valor del usuario convertido al tipo de la columna."""
    if kind == "date":
        return date.fromisoformat(value)
    if kind == "datetime":
        return datetime.fromisoformat(value)
    return float(value) if kind == "float" else value


def _check_value(value: object, kind: ColumnType, column: str) -> None:
    valid = {
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "float": isinstance(value, int | float) and not isinstance(value, bool),
        "boolean": isinstance(value, bool),
    }.get(kind, isinstance(value, str))
    if not valid:
        raise EngineOperationError(f"Valor incompatible con {column} ({kind})")
    if kind in TEMPORAL:
        try:
            parsed = literal(value, kind)
        except ValueError as exc:
            raise EngineOperationError(f"Fecha no valida en {column}") from exc
        if kind == "datetime" and parsed.tzinfo is not None:
            raise EngineOperationError("Las fechas con hora no admiten zona horaria")


def _check_condition(condition: Condition, kind: ColumnType) -> None:
    value = condition.value
    if condition.op in {"is_null", "not_null"}:
        return
    if condition.op == "contains":
        if kind != "string" or not isinstance(value, str):
            raise EngineOperationError("contains exige una columna y un valor de texto")
    elif condition.op == "in":
        if not isinstance(value, list) or not value:
            raise EngineOperationError("in exige una lista no vacia")
        for item in value:
            _check_value(item, kind, condition.column)
    elif value is None or isinstance(value, list):
        raise EngineOperationError(f"{condition.op} exige un valor")
    else:
        _check_value(value, kind, condition.column)
