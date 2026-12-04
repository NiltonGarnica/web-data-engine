"""Similitud de Jaccard sobre shingles: J(A, B) = |A ∩ B| / |A ∪ B|."""

import re

_WORD = re.compile(r"\w+")


def shingles(text: str, size: int = 5) -> frozenset[int]:
    """Conjunto de secuencias de `size` palabras. Tiempo y espacio O(n)."""
    words = _WORD.findall(text.casefold())
    if not words:
        return frozenset()
    if len(words) < size:
        return frozenset([hash(tuple(words))])
    return frozenset(hash(tuple(words[i : i + size])) for i in range(len(words) - size + 1))


def jaccard(a: frozenset[int], b: frozenset[int]) -> float:
    """Tiempo O(min(|A|, |B|))."""
    if not a and not b:
        return 1.0
    common = len(a & b)
    return common / (len(a) + len(b) - common)


def upper_bound(a: frozenset[int], b: frozenset[int]) -> float:
    """Cota superior O(1): permite descartar sin intersecar."""
    largest = max(len(a), len(b))
    return min(len(a), len(b)) / largest if largest else 1.0
