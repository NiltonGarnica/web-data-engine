"""Similitud de Jaccard sobre shingles: J(A, B) = |A ∩ B| / |A ∪ B|.

Los conjuntos son arrays ordenados de uint64 (8 bytes por shingle) en vez de set de Python.
"""

import re
from hashlib import blake2b

import numpy as np

_WORD = re.compile(r"\w+")
Shingles = np.ndarray


def words(text: str) -> list[str]:
    return _WORD.findall(text.casefold())


def stable_hash(text: str) -> int:
    """64 bits. A diferencia de hash(), da lo mismo en cada proceso."""
    return int.from_bytes(blake2b(text.encode("utf-8", "replace"), digest_size=8).digest())


def shingles(text: str, size: int = 5) -> Shingles:
    """Secuencias unicas de `size` palabras. Tiempo O(n log n), espacio O(n)."""
    tokens = words(text)
    if not tokens:
        return np.empty(0, dtype=np.uint64)
    if len(tokens) < size:
        parts = [" ".join(tokens)]
    else:
        parts = [" ".join(tokens[i : i + size]) for i in range(len(tokens) - size + 1)]
    return np.unique(np.array([stable_hash(p) for p in parts], dtype=np.uint64))


def jaccard(a: Shingles, b: Shingles) -> float:
    """Tiempo O((n + m) log(n + m))."""
    if not len(a) and not len(b):
        return 1.0
    common = len(np.intersect1d(a, b, assume_unique=True))
    return common / (len(a) + len(b) - common)


def upper_bound(a: Shingles, b: Shingles) -> float:
    """Cota superior O(1): permite descartar sin intersecar."""
    largest = max(len(a), len(b))
    return min(len(a), len(b)) / largest if largest else 1.0
