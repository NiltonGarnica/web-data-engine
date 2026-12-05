"""Division en entrenamiento, validacion y prueba sin contaminacion.

Los registros del mismo grupo (misma fuente o dominio) y los casi duplicados entre si van siempre a
la misma division: si no, el modelo veria en prueba lo que ya vio al entrenar.
"""

import hashlib
from collections.abc import Sequence

from app.algorithms.jaccard import jaccard, shingles
from app.algorithms.minhash import MinHashLSH, signature
from app.schemas.datasets import Split, SplitRatios

NEAR_DUPLICATE = 0.85


class UnionFind:
    def __init__(self, size: int):
        self.parent = list(range(size))

    def find(self, item: int) -> int:
        while self.parent[item] != item:
            self.parent[item] = self.parent[self.parent[item]]
            item = self.parent[item]
        return item

    def union(self, a: int, b: int) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        self.parent[max(ra, rb)] = min(ra, rb)
        return True


def merge_near_duplicates(texts: Sequence[str], groups: list[str]) -> tuple[list[str], int]:
    """Une los grupos de textos casi iguales. Devuelve (grupos, uniones hechas)."""
    keys = sorted(set(groups))
    index = {k: i for i, k in enumerate(keys)}
    union = UnionFind(len(keys))
    lsh, sets, merged = MinHashLSH(), [], 0
    for position, text in enumerate(texts):
        current = shingles(text)
        sets.append(current)
        if not len(current):
            continue
        value = signature(current)
        for other in lsh.candidates(value):
            if jaccard(current, sets[other]) >= NEAR_DUPLICATE:
                merged += union.union(index[groups[position]], index[groups[other]])
        lsh.add(position, value)
    return [keys[union.find(index[g])] for g in groups], merged


def assign(group: str, ratios: SplitRatios, seed: int) -> Split:
    """Determinista: el mismo grupo y semilla dan siempre la misma division."""
    digest = hashlib.sha256(f"{seed}:{group}".encode()).digest()
    value = int.from_bytes(digest[:8]) / 2**64
    if value < ratios.train:
        return "train"
    return "validation" if value < ratios.train + ratios.validation else "test"
