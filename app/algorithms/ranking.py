"""Ordenacion y fusion de listas."""

from collections.abc import Mapping, Sequence

RRF_K = 60


def rank(scores: Mapping[int, float]) -> list[int]:
    """Mayor puntuacion primero; empates por posicion, para que sea reproducible."""
    return sorted(scores, key=lambda p: (-scores[p], p))


def reciprocal_rank_fusion(rankings: Sequence[Sequence[int]], k: int = RRF_K) -> dict[int, float]:
    """RRF(d) = suma de 1 / (k + posicion). Solo usa el orden: no exige escalas comparables."""
    totals: dict[int, float] = {}
    for ranking in rankings:
        for position, item in enumerate(ranking, start=1):
            totals[item] = totals.get(item, 0.0) + 1 / (k + position)
    return totals
