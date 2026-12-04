from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

ColumnType = Literal["integer", "float", "string", "boolean", "date", "datetime"]
Schema = dict[str, ColumnType]
Scalar = bool | int | float | str
Record = dict[str, Any]


class Step(BaseModel):
    model_config = {"extra": "forbid"}


class Condition(Step):
    column: str
    op: Literal["eq", "ne", "gt", "ge", "lt", "le", "in", "contains", "is_null", "not_null"]
    value: Scalar | list[Scalar] | None = None


class Select(Step):
    kind: Literal["select"] = "select"
    columns: list[str] = Field(min_length=1)


class Filter(Step):
    """Todas las condiciones deben cumplirse. Una comparacion con nulo excluye la fila."""

    kind: Literal["filter"] = "filter"
    conditions: list[Condition] = Field(min_length=1)


class DropDuplicates(Step):
    """Conserva la primera aparicion y el orden."""

    kind: Literal["drop_duplicates"] = "drop_duplicates"
    columns: list[str] | None = Field(None, min_length=1)


class DropNulls(Step):
    kind: Literal["drop_nulls"] = "drop_nulls"
    columns: list[str] | None = Field(None, min_length=1)


class FillNulls(Step):
    kind: Literal["fill_nulls"] = "fill_nulls"
    values: dict[str, Scalar] = Field(min_length=1)


class Cast(Step):
    """Lo que no se puede convertir queda nulo."""

    kind: Literal["cast"] = "cast"
    types: Schema = Field(min_length=1)


class Sort(Step):
    """Estable y con nulos al final, tambien en orden descendente."""

    kind: Literal["sort"] = "sort"
    by: list[str] = Field(min_length=1)
    descending: bool = False


class Aggregation(Step):
    column: str
    function: Literal["sum", "mean", "min", "max", "count", "n_unique", "std", "median"]
    alias: str


class GroupBy(Step):
    """El nulo forma su propio grupo. Resultado ordenado por las claves."""

    kind: Literal["group_by"] = "group_by"
    keys: list[str] = Field(min_length=1)
    aggregations: list[Aggregation] = Field(min_length=1)


class Normalize(Step):
    """min_max o z_score (ddof=1). Una columna constante da 0."""

    kind: Literal["normalize"] = "normalize"
    columns: list[str] = Field(min_length=1)
    method: Literal["min_max", "z_score"] = "min_max"


Operation = Annotated[
    Select | Filter | DropDuplicates | DropNulls | FillNulls | Cast | Sort | GroupBy | Normalize,
    Field(discriminator="kind"),
]


class PipelineSpec(BaseModel):
    operations: list[Operation]


class ColumnStats(BaseModel):
    column: str
    count: int
    null_count: int
    mean: float | None
    std: float | None
    min: float | None
    q25: float | None
    median: float | None
    q75: float | None
    max: float | None
