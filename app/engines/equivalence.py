"""Comprueba que dos motores producen lo mismo antes de comparar velocidades."""

import math

from app.schemas.engines import Record


def differences(
    expected: list[Record], actual: list[Record], tolerance: float = 1e-9, limit: int = 10
) -> list[str]:
    """Lista vacia si son equivalentes: mismo orden, columnas, tipos y valores."""
    if len(expected) != len(actual):
        return [f"filas: {len(expected)} != {len(actual)}"]
    found: list[str] = []
    for row, (a, b) in enumerate(zip(expected, actual, strict=True)):
        if list(a) != list(b):
            return [f"columnas: {list(a)} != {list(b)}"]
        for column in a:
            if not _same(a[column], b[column], tolerance):
                found.append(f"fila {row}, {column}: {a[column]!r} != {b[column]!r}")
                if len(found) >= limit:
                    return found
    return found


def _same(a: object, b: object, tolerance: float) -> bool:
    if type(a) is not type(b):
        return False
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=tolerance, abs_tol=tolerance)
    return a == b
