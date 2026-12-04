"""Comparacion vectorizada de resultados grandes, sin convertirlos en registros Python."""

import json
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from app.engines.equivalence import differences

TOLERANCE = 1e-9


def _same_column(a: pa.ChunkedArray, b: pa.ChunkedArray) -> bool:
    if pa.types.is_floating(a.type) != pa.types.is_floating(b.type):
        return False
    if not pa.types.is_floating(a.type):
        # string y large_string son el mismo tipo logico.
        if pa.types.is_large_string(b.type) or pa.types.is_string_view(b.type):
            b = b.cast(pa.string())
        if pa.types.is_large_string(a.type) or pa.types.is_string_view(a.type):
            a = a.cast(pa.string())
        return a.type == b.type and a.equals(b)
    if not pc.is_null(a).equals(pc.is_null(b)):
        return False
    left = a.fill_null(0.0).to_numpy()
    right = b.fill_null(0.0).to_numpy()
    return bool(np.allclose(left, right, rtol=TOLERANCE, atol=TOLERANCE, equal_nan=True))


def _first_difference(a: pa.ChunkedArray, b: pa.ChunkedArray) -> str:
    """Primera fila distinta y cuantas hay, para poder investigar."""
    if a.null_count != b.null_count:
        return f"nulos {a.null_count} != {b.null_count}"
    left, right = a.to_pylist(), b.to_pylist()
    rows = [i for i, (x, y) in enumerate(zip(left, right, strict=True)) if x != y]
    if not rows:
        return f"tipos {a.type} y {b.type}"
    return f"{len(rows)} filas; fila {rows[0]}: {left[rows[0]]!r} != {right[rows[0]]!r}"


def compare_outputs(reference: Path, other: Path) -> str | None:
    """None si son equivalentes; si no, el motivo."""
    if (reference / "result.json").exists():
        a = json.loads((reference / "result.json").read_text())
        b = json.loads((other / "result.json").read_text())
        found = differences(a, b)
        return found[0] if found else None
    a, b = pq.read_table(reference / "result.parquet"), pq.read_table(other / "result.parquet")
    if a.column_names != b.column_names:
        return "columnas distintas"
    if a.num_rows != b.num_rows:
        return f"filas: {a.num_rows} != {b.num_rows}"
    for name in a.column_names:
        if not _same_column(a[name], b[name]):
            return f"columna distinta: {name}; {_first_difference(a[name], b[name])}"
    return None
