"""SimHash: huella de 64 bits; textos parecidos difieren en pocos bits."""

from collections import Counter, defaultdict

import numpy as np

from app.algorithms.jaccard import stable_hash, words

BITS = 64
BANDS = 4
BAND_BITS = BITS // BANDS
# Con 4 bandas, si difieren como mucho 3 bits alguna banda es identica (principio del palomar).
MAX_INDEXED_DISTANCE = BANDS - 1
_SHIFTS = np.arange(BITS, dtype=np.uint64)


def simhash(text: str, size: int = 3) -> int:
    """Cada shingle vota +peso o -peso en cada bit. Tiempo O(n·64), espacio O(n)."""
    tokens = words(text)
    if not tokens:
        return 0
    count = max(len(tokens) - size + 1, 1)
    features = Counter(" ".join(tokens[i : i + size]) for i in range(count))
    hashes = np.array([stable_hash(f) for f in features], dtype=np.uint64)
    weights = np.array(list(features.values()), dtype=np.int64)
    votes = np.zeros(BITS, dtype=np.int64)
    for start in range(0, len(hashes), 4096):
        bits = (hashes[start : start + 4096, None] >> _SHIFTS[None, :]) & np.uint64(1)
        signs = bits.astype(np.int64) * 2 - 1
        votes += weights[start : start + 4096] @ signs
    return sum(1 << i for i, vote in enumerate(votes.tolist()) if vote > 0)


def hamming(a: int, b: int) -> int:
    """Bits distintos. Tiempo O(1)."""
    return (a ^ b).bit_count()


class SimHashIndex:
    """Encuentra todas las huellas a distancia <= 3 sin recorrerlas todas."""

    def __init__(self) -> None:
        self._values: list[int] = []
        self._tables: list[dict[int, list[int]]] = [defaultdict(list) for _ in range(BANDS)]

    @staticmethod
    def _keys(value: int) -> list[int]:
        mask = (1 << BAND_BITS) - 1
        return [(value >> (BAND_BITS * i)) & mask for i in range(BANDS)]

    def add(self, value: int) -> int:
        position = len(self._values)
        self._values.append(value)
        for table, key in zip(self._tables, self._keys(value), strict=True):
            table[key].append(position)
        return position

    def near(self, value: int, distance: int = MAX_INDEXED_DISTANCE) -> list[int]:
        if not 0 <= distance <= MAX_INDEXED_DISTANCE:
            raise ValueError(f"La distancia debe estar entre 0 y {MAX_INDEXED_DISTANCE}")
        found: set[int] = set()
        for table, key in zip(self._tables, self._keys(value), strict=True):
            found.update(table.get(key, ()))
        return sorted(p for p in found if hamming(self._values[p], value) <= distance)
