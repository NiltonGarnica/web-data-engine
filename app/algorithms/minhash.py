"""MinHash: estima Jaccard con firmas de tamano fijo, y LSH para encontrar candidatos.

P(min h(A) = min h(B)) = J(A, B). Con k funciones, la fraccion de minimos iguales estima J con
error tipico sqrt(J(1 - J) / k).
"""

from collections import defaultdict

import numpy as np

from app.algorithms.jaccard import Shingles

PERMUTATIONS = 128
BANDS = 32
ROWS = PERMUTATIONS // BANDS
_SEEDS = np.random.default_rng(20261203).integers(0, 2**64, PERMUTATIONS, dtype=np.uint64)
_BATCH = 4096


def _mix(values: np.ndarray) -> np.ndarray:
    """Finalizador de SplitMix64: cada semilla se comporta como una funcion hash distinta."""
    values = (values ^ (values >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    values = (values ^ (values >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    return values ^ (values >> np.uint64(31))


def signature(items: Shingles) -> np.ndarray:
    """Tiempo O(n·k), espacio O(k): se procesa por lotes."""
    result = np.full(PERMUTATIONS, np.iinfo(np.uint64).max, dtype=np.uint64)
    for start in range(0, len(items), _BATCH):
        batch = items[start : start + _BATCH, None] ^ _SEEDS[None, :]
        np.minimum(result, _mix(batch).min(axis=0), out=result)
    return result


def estimate(a: np.ndarray, b: np.ndarray) -> float:
    """Tiempo O(k)."""
    return float(np.mean(a == b))


def candidate_probability(similarity: float) -> float:
    """Probabilidad de que LSH proponga una pareja: 1 - (1 - s^r)^b."""
    return 1 - (1 - similarity**ROWS) ** BANDS


class MinHashLSH:
    """Dos firmas son candidatas si coinciden en alguna banda completa."""

    def __init__(self) -> None:
        self._tables: list[dict[bytes, list[int]]] = [defaultdict(list) for _ in range(BANDS)]

    @staticmethod
    def _keys(values: np.ndarray) -> list[bytes]:
        return [row.tobytes() for row in values.reshape(BANDS, ROWS)]

    def add(self, position: int, values: np.ndarray) -> None:
        for table, key in zip(self._tables, self._keys(values), strict=True):
            table[key].append(position)

    def candidates(self, values: np.ndarray) -> list[int]:
        """Orden de insercion. Tiempo esperado O(b + candidatos)."""
        found: set[int] = set()
        for table, key in zip(self._tables, self._keys(values), strict=True):
            found.update(table.get(key, ()))
        return sorted(found)
