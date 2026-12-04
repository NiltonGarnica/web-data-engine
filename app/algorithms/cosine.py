"""Similitud coseno: cos(a, b) = a·b / (|a| |b|)."""

import math
from collections.abc import Mapping

import numpy as np


def sparse_cosine(a: Mapping[str, float], b: Mapping[str, float]) -> float:
    """Vectores dispersos. Tiempo O(min(|a|, |b|)) mas las normas."""
    if len(a) > len(b):
        a, b = b, a
    norm = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
    return sum(v * b.get(k, 0.0) for k, v in a.items()) / norm if norm else 0.0


def dense_cosine(query: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    """Una consulta contra n vectores de dimension d. Tiempo O(n·d). Norma cero da 0."""
    norms = np.linalg.norm(matrix, axis=1) * np.linalg.norm(query)
    with np.errstate(invalid="ignore", divide="ignore"):
        values = np.where(norms > 0, matrix @ query / norms, 0.0)
    return values
