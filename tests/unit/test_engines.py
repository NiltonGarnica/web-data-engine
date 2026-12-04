"""Cada prueba se ejecuta en todos los motores y exige el mismo resultado."""

import json

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import TypeAdapter, ValidationError

from app.core.exceptions import EngineOperationError
from app.engines.equivalence import differences
from app.engines.pandas_engine import PandasEngine
from app.engines.polars_engine import PolarsEngine
from app.schemas.engines import Aggregation, Condition, Operation, PipelineSpec

ENGINES = [PandasEngine(), PolarsEngine(), PolarsEngine(lazy=True),
           PolarsEngine(lazy=True, streaming=True)]  # fmt: skip
SCHEMA = {"k": "string", "n": "integer", "f": "float", "b": "boolean", "d": "date",
          "t": "datetime"}  # fmt: skip
ROWS = [
    {"k": "b", "n": 2, "f": 1.5, "b": True, "d": "2024-01-31", "t": "2024-01-31T10:00:00"},
    {"k": "a", "n": None, "f": float("nan"), "b": None, "d": None, "t": None},
    {"k": None, "n": 5, "f": -2.0, "b": False, "d": "2023-12-01", "t": "2023-12-01T00:00:01"},
    {"k": "a", "n": 2, "f": None, "b": True, "d": "2024-02-29", "t": "2024-02-29T23:59:59"},
    {"k": "b", "n": 2, "f": 1.5, "b": True, "d": "2024-01-31", "t": "2024-01-31T10:00:00"},
    {"k": "ñ,\"x\"\nz", "n": 9007199254740993, "f": 0.1, "b": False, "d": "2024-01-01",
     "t": "2024-01-01T00:00:00"},
]  # fmt: skip
CLEAN = [{**r, "f": None} if r["f"] != r["f"] else r for r in ROWS]

engines = pytest.mark.parametrize("engine", ENGINES, ids=lambda e: f"{e.name}-{id(e) % 97}")


def frame(engine, rows=ROWS, schema=SCHEMA):
    return engine.from_records(rows, schema)


def agree(action):
    """Ejecuta en todos los motores, exige igualdad y devuelve el resultado."""
    results = [e.to_records(action(e)) for e in ENGINES]
    for engine, result in zip(ENGINES[1:], results[1:], strict=True):
        assert differences(results[0], result) == [], engine.name
    return results[0]


def column(records, name):
    return [r[name] for r in records]


def test_ida_y_vuelta_y_nan_como_nulo():
    assert agree(frame) == CLEAN


@engines
@pytest.mark.parametrize("fmt", ["csv", "json", "jsonl", "parquet"])
def test_exportar_y_leer(engine, fmt, tmp_path):
    path = tmp_path / f"x.{fmt}"
    engine.write(frame(engine), path, fmt)
    for reader in ENGINES:
        result = reader.to_records(reader.read(path, fmt, SCHEMA))
        assert differences(CLEAN, result) == []


@engines
def test_lectura_de_columnas(engine, tmp_path):
    engine.write(frame(engine), tmp_path / "x.parquet", "parquet")
    result = engine.read(tmp_path / "x.parquet", "parquet", columns=["n", "k"])
    assert list(engine.schema(result)) == ["n", "k"]


@engines
def test_csv_vacio_entrecomillado_es_nulo(engine, tmp_path):
    path = tmp_path / "x.csv"
    path.write_text('a,b,extra\n"",1,z\nNA,,z\n', encoding="utf-8")
    result = engine.read(path, "csv", {"b": "integer", "a": "string"})
    assert engine.to_records(result) == [{"b": 1, "a": None}, {"b": None, "a": "NA"}]


@engines
def test_json_con_claves_ausentes(engine, tmp_path):
    rows = [{"a": 1}, {"b": "x", "z": 0}]
    (tmp_path / "x.json").write_text(json.dumps(rows))
    (tmp_path / "x.jsonl").write_text("\n".join(map(json.dumps, rows)))
    for fmt in ("json", "jsonl"):
        result = engine.read(tmp_path / f"x.{fmt}", fmt, {"a": "integer", "b": "string"})
        assert engine.to_records(result) == [{"a": 1, "b": None}, {"a": None, "b": "x"}]


@engines
def test_errores_de_lectura(engine, tmp_path):
    with pytest.raises(EngineOperationError):
        engine.read(tmp_path / "no.csv", "csv", SCHEMA)
    (tmp_path / "x.csv").write_text("a\nno-numero\n")
    with pytest.raises(EngineOperationError):
        engine.read(tmp_path / "x.csv", "csv")
    with pytest.raises(EngineOperationError):
        bad = engine.read(tmp_path / "x.csv", "csv", {"a": "integer"})
        engine.to_records(bad)
    (tmp_path / "x.json").write_text("{}")
    with pytest.raises(EngineOperationError):
        engine.read(tmp_path / "x.json", "json", {"a": "integer"})


@pytest.mark.parametrize(
    "name,op,value,count",
    [("n", "eq", 2, 3), ("n", "ne", 2, 2), ("f", "gt", 0, 3), ("f", "le", 0.1, 2),
     ("k", "in", ["a", "ñ,\"x\"\nz"], 3), ("k", "contains", ".", 0), ("k", "contains", "x", 1),
     ("d", "ge", "2024-01-31", 3), ("t", "lt", "2024-01-01T00:00:00", 1), ("b", "eq", True, 3),
     ("k", "is_null", None, 1), ("f", "not_null", None, 4), ("d", "in", ["2024-02-29"], 1)],
)  # fmt: skip
def test_filtros(name, op, value, count):
    conditions = [Condition(column=name, op=op, value=value)]
    assert len(agree(lambda e: e.filter(frame(e), conditions))) == count


def test_filtros_combinados_y_seleccion():
    conditions = [Condition(column="n", op="eq", value=2), Condition(column="f", op="not_null")]
    result = agree(lambda e: e.select(e.filter(frame(e), conditions), ["f", "n"]))
    assert result == [{"f": 1.5, "n": 2}] * 2


def test_duplicados_y_nulos():
    assert len(agree(lambda e: e.drop_duplicates(frame(e)))) == 5
    first = agree(lambda e: e.drop_duplicates(frame(e), ["k"]))
    assert column(first, "n") == [2, None, 5, 9007199254740993]
    assert len(agree(lambda e: e.drop_nulls(frame(e)))) == 3
    assert len(agree(lambda e: e.drop_nulls(frame(e), ["n"]))) == 5
    values = {"k": "?", "n": 0, "f": 1, "b": False, "d": "2000-01-01", "t": "2000-01-01T00:00:00"}
    filled = agree(lambda e: e.fill_nulls(frame(e), values))
    assert filled[1] == {**values, "k": "a", "f": 1.0}


def test_orden_estable_con_nulos_al_final():
    result = agree(lambda e: e.sort(frame(e), ["n"], descending=True))
    assert column(result, "n") == [9007199254740993, 5, 2, 2, 2, None]
    assert column(result, "k")[2:5] == ["b", "a", "b"]
    assert column(agree(lambda e: e.sort(frame(e), ["k", "n"])), "k")[-1] is None


TEXTS = ["1", " +2 ", "-3", "1.5", "x", "", None, "1e3", "true", "FALSE", "2024-02-29",
         "2024-02-30", "2024-13-01", "2024-01-01T25:00:00", "2024-01-01T10:00:00", "٣",
         "99999999999999999999", "1_000", "inf", ".5", "5.", "+-1"]  # fmt: skip


@pytest.mark.parametrize("target", ["integer", "float", "boolean", "date", "datetime"])
def test_conversion_de_texto(target):
    rows = [{"a": t} for t in TEXTS]
    result = agree(lambda e: e.cast(frame(e, rows, {"a": "string"}), {"a": target}))
    by_text = dict(zip(TEXTS, column(result, "a"), strict=True))
    expected = {
        "integer": {"1": 1, " +2 ": 2, "-3": -3},
        "float": {"1.5": 1.5, "1e3": 1000.0, ".5": 0.5, "5.": 5.0, " +2 ": 2.0},
        "boolean": {"1": True, "true": True, "FALSE": False},
        "date": {"2024-02-29": "2024-02-29"},
        "datetime": {"2024-01-01T10:00:00": "2024-01-01T10:00:00"},
    }[target]
    for text, value in expected.items():
        assert by_text[text] == value
    for text in ("x", "", None, "٣", "inf", "+-1", "2024-02-30", "2024-13-01"):
        assert by_text[text] is None


@pytest.mark.parametrize(
    "source,target,values,expected",
    [("float", "integer", [1.0, 1.5, None, 1e300, -2.0], [1, None, None, None, -2]),
     ("integer", "string", [1, None, -2], ["1", None, "-2"]),
     ("integer", "float", [1, None], [1.0, None]),
     ("boolean", "integer", [True, False, None], [1, 0, None]),
     ("date", "string", ["2024-01-31", None], ["2024-01-31", None]),
     ("datetime", "date", ["1969-12-31T23:00:00", None], ["1969-12-31", None])],
)  # fmt: skip
def test_otras_conversiones(source, target, values, expected):
    rows = [{"a": v} for v in values]
    result = agree(lambda e: e.cast(frame(e, rows, {"a": source}), {"a": target}))
    assert column(result, "a") == expected


def aggregations():
    items = [(c, f) for c in "nf" for f in ("sum", "mean", "min", "max", "count", "n_unique",
                                            "std", "median")]  # fmt: skip
    items += [("d", "min"), ("d", "max"), ("t", "max"), ("b", "count"), ("d", "n_unique")]
    return [Aggregation(column=c, function=f, alias=f"{c}_{f}") for c, f in items]


def test_agrupacion():
    result = agree(lambda e: e.group_by(frame(e), ["k"], aggregations()))
    assert column(result, "k") == ["a", "b", "ñ,\"x\"\nz", None]  # fmt: skip
    a, b = result[0], result[1]
    assert (a["n_sum"], a["n_count"], a["f_sum"], a["f_mean"]) == (2, 1, 0.0, None)
    assert (b["n_sum"], b["n_n_unique"], b["f_std"], b["d_min"]) == (4, 1, 0.0, "2024-01-31")
    assert agree(lambda e: e.group_by(frame(e), ["b", "k"], aggregations()[:3]))


def test_join():
    right_schema = {"k": "string", "n": "integer", "z": "string"}
    right = [{"k": "a", "n": 1, "z": "x"}, {"k": "a", "n": 2, "z": "y"},
             {"k": None, "n": 3, "z": "nulo"}, {"k": "q", "n": 4, "z": "w"}]  # fmt: skip

    def action(how):
        return lambda e: e.join(frame(e), frame(e, right, right_schema), ["k"], how)

    inner = agree(action("inner"))
    assert [(r["k"], r["n_right"], r["z"]) for r in inner] == [
        ("a", 1, "x"), ("a", 2, "y"), ("a", 1, "x"), ("a", 2, "y"),
    ]  # fmt: skip
    left = agree(action("left"))
    assert len(left) == 8 and left[3]["k"] is None and left[3]["z"] is None


@pytest.mark.parametrize("method", ["min_max", "z_score"])
def test_normalizacion(method):
    result = agree(lambda e: e.normalize(frame(e), ["f"], method))
    assert result[1]["f"] is None
    if method == "min_max":
        assert max(v for v in column(result, "f") if v is not None) == 1.0
    rows = [{"a": 3.0}, {"a": None}, {"a": 3.0}]
    constant = agree(lambda e: e.normalize(frame(e, rows, {"a": "float"}), ["a"], method))
    assert column(constant, "a") == [0.0, None, 0.0]


def test_estadisticas():
    results = [e.describe(frame(e), ["f", "n"]) for e in ENGINES]
    reference = [s.model_dump() for s in results[0]]
    for other in results[1:]:
        assert differences(reference, [s.model_dump() for s in other]) == []
    f = results[0][0]
    assert (f.count, f.null_count, f.min, f.max) == (4, 2, -2.0, 1.5)
    assert f.q25 == pytest.approx(-0.425)


def test_tabla_vacia():
    def empty(e):
        return frame(e, [], SCHEMA)

    assert agree(empty) == []
    assert agree(lambda e: e.group_by(empty(e), ["k"], aggregations())) == []
    assert agree(lambda e: e.normalize(empty(e), ["f"])) == []
    assert agree(lambda e: e.join(empty(e), frame(e), ["k"])) == []
    assert agree(lambda e: e.sort(e.drop_duplicates(empty(e)), ["n"])) == []
    stats = [e.describe(empty(e), ["n"])[0].model_dump() for e in ENGINES]
    assert all(s == stats[0] for s in stats) and stats[0]["mean"] is None


@engines
def test_operaciones_invalidas(engine):
    data = frame(engine)
    cases = [
        lambda: engine.select(data, ["zzz"]),
        lambda: engine.select(data, ["n", "n"]),
        lambda: engine.filter(data, [Condition(column="n", op="eq", value="2")]),
        lambda: engine.filter(data, [Condition(column="n", op="eq", value=True)]),
        lambda: engine.filter(data, [Condition(column="d", op="eq", value="ayer")]),
        lambda: engine.filter(data, [Condition(column="n", op="contains", value="2")]),
        lambda: engine.filter(data, [Condition(column="n", op="in", value=[])]),
        lambda: engine.filter(data, [Condition(column="n", op="eq")]),
        lambda: engine.fill_nulls(data, {"n": 1.5}),
        lambda: engine.cast(data, {"f": "string"}),
        lambda: engine.normalize(data, ["k"]),
        lambda: engine.group_by(data, ["n"], [Aggregation(column="k", function="sum", alias="s")]),
        lambda: engine.group_by(data, ["n"], [Aggregation(column="f", function="sum", alias="n")]),
        lambda: engine.join(data, frame(engine, [], {"k": "integer"}), ["k"]),
        lambda: engine.join(data, frame(engine, [], {"k": "string"}), []),
    ]
    for case in cases:
        with pytest.raises(EngineOperationError):
            case()


def test_pipeline_declarativo():
    spec = PipelineSpec.model_validate({"operations": [
        {"kind": "drop_duplicates"},
        {"kind": "filter", "conditions": [{"column": "n", "op": "not_null"}]},
        {"kind": "fill_nulls", "values": {"k": "sin clave"}},
        {"kind": "cast", "types": {"b": "integer"}},
        {"kind": "normalize", "columns": ["f"], "method": "z_score"},
        {"kind": "drop_nulls", "columns": ["b"]},
        {"kind": "group_by", "keys": ["k"], "aggregations": [
            {"column": "b", "function": "sum", "alias": "total"}]},
        {"kind": "sort", "by": ["total"], "descending": True},
        {"kind": "select", "columns": ["k", "total"]},
    ]})  # fmt: skip
    result = agree(lambda e: e.run(frame(e), spec))
    assert column(result, "total") == [1, 1, 0, 0]
    with pytest.raises(ValidationError):
        TypeAdapter(Operation).validate_python({"kind": "eval", "code": "1"})


def test_polars_lazy_aplica_pushdown(tmp_path):
    lazy = PolarsEngine(lazy=True)
    path = tmp_path / "x.parquet"
    lazy.write(frame(lazy), path, "parquet")
    plan = lazy.select(
        lazy.filter(lazy.read(path, "parquet"), [Condition(column="n", op="eq", value=2)]), ["k"]
    )
    optimized = lazy.explain(plan)
    assert "SELECTION" in optimized  # predicate pushdown: el filtro esta en la lectura
    assert "PROJECT 2/6" in optimized  # projection pushdown: solo n y k
    assert "SELECTION" not in lazy.explain(plan, optimized=False)
    assert lazy.to_records(plan) == [{"k": "b"}, {"k": "a"}, {"k": "b"}]
    with pytest.raises(EngineOperationError):
        PolarsEngine().explain(frame(PolarsEngine()))
    assert lazy.threads() >= 1


def test_comparador_detecta_diferencias():
    assert differences([{"a": 1.0}], [{"a": 1.0 + 1e-12}]) == []
    for other in ([], [{"b": 1.0}], [{"a": 1}], [{"a": 1.1}], [{"a": None}]):
        assert differences([{"a": 1.0}], other)
    assert differences([{"a": True}], [{"a": 1}])


VALUES = st.fixed_dictionaries(
    {
        "k": st.none() | st.sampled_from(["a", "b", "ñ", ""]),
        "n": st.none() | st.integers(-1000, 1000),
        "f": st.none() | st.floats(-1e6, 1e6).map(lambda x: round(x, 4)),
    }
)
SMALL = {"k": "string", "n": "integer", "f": "float"}


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(VALUES, max_size=25), st.lists(VALUES, max_size=8))
def test_equivalencia_con_datos_aleatorios(rows, other):
    pairs = [("n", "sum"), ("n", "median"), ("n", "count"), ("f", "min"), ("k", "n_unique")]
    items = [Aggregation(column=c, function=f, alias=f"{c}_{f}") for c, f in pairs]

    def data(e):
        return frame(e, rows, SMALL)

    agree(lambda e: e.drop_duplicates(data(e), ["k", "n"]))
    agree(lambda e: e.sort(data(e), ["k", "f"], descending=True))
    agree(lambda e: e.group_by(data(e), ["k"], items))
    agree(lambda e: e.normalize(data(e), ["n"]))
    agree(lambda e: e.join(data(e), frame(e, other, SMALL), ["k"], "left"))
    agree(lambda e: e.filter(data(e), [Condition(column="n", op="ne", value=0)]))


def test_cero_negativo_se_unifica():
    rows = [{"k": "a", "f": 0.0}, {"k": "b", "f": -0.0}, {"k": "c", "f": None}]
    schema = {"k": "string", "f": "float"}
    result = agree(lambda e: e.sort(frame(e, rows, schema), ["f", "k"], descending=True))
    assert column(result, "k") == ["b", "a", "c"]
    assert len(agree(lambda e: e.drop_duplicates(frame(e, rows, schema), ["f"]))) == 2
    assert str(column(result, "f")[0]) == "0.0"
