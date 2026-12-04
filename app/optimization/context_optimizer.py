"""Seleccion de fragmentos dentro de un presupuesto de tokens.

Adaptive Context Optimizer (ACO): puntuacion lineal con penalizacion por redundancia, elegida
de forma voraz por ganancia por token. Es una variante de MMR (Carbonell y Goldstein, 1998) con la
seleccion voraz con coste de Lin y Bilmes (2010); no es un metodo nuevo. Ver docs/fase-9.md.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal

import numpy as np

from app.algorithms.tokenization import terms

Method = Literal["aco", "mmr", "relevance", "knapsack", "first"]


@dataclass(frozen=True)
class Candidate:
    position: int  # orden original en el documento
    tokens: int
    relevance: float  # 0..1
    quality: float  # 0..1
    terms: frozenset[str] = field(repr=False)

    @property
    def density(self) -> float:
        """Terminos distintos por token: castiga relleno y repeticiones. 0..1."""
        return min(len(self.terms) / self.tokens, 1.0) if self.tokens else 0.0


@dataclass(frozen=True)
class Weights:
    """Fijados antes de evaluar; no se ajustaron con las consultas de prueba."""

    relevance: float = 0.7
    quality: float = 0.1
    density: float = 0.1
    redundancy: float = 0.5


DEFAULT_WEIGHTS = Weights()


def make_candidate(position: int, text: str, tokens: int, relevance: float, quality: float):
    return Candidate(position, tokens, relevance, quality, frozenset(terms(text)))


def overlap(a: Candidate, b: Candidate) -> float:
    """Jaccard de terminos."""
    if not a.terms and not b.terms:
        return 1.0
    return len(a.terms & b.terms) / len(a.terms | b.terms)


def _base(c: Candidate, w: Weights) -> float:
    return w.relevance * c.relevance + w.quality * c.quality + w.density * c.density


def _greedy(
    items: Sequence[Candidate], budget: int, gain: Callable[[Candidate, list[Candidate]], float]
) -> list[Candidate]:
    """Elige la mayor ganancia por token que quepa. O(n^2) evaluaciones de ganancia."""
    chosen: list[Candidate] = []
    left = list(items)
    remaining = budget
    while True:
        fitting = [c for c in left if c.tokens <= remaining]
        scored = [(gain(c, chosen) / c.tokens, c) for c in fitting if c.tokens > 0]
        scored = [(g, c) for g, c in scored if g > 0]
        if not scored:
            return chosen
        _, best = max(scored, key=lambda item: (item[0], -item[1].position))
        chosen.append(best)
        left.remove(best)
        remaining -= best.tokens


def select(
    items: Sequence[Candidate],
    budget: int,
    method: Method = "aco",
    weights: Weights = DEFAULT_WEIGHTS,
    mmr_lambda: float = 0.7,
) -> list[Candidate]:
    """Devuelve los elegidos en el orden del documento: se lee mejor que por puntuacion."""
    if budget < 1:
        raise ValueError("El presupuesto debe ser positivo")
    relevant = [c for c in items if c.relevance > 0]
    if method == "first":
        chosen, used = [], 0
        for c in sorted(items, key=lambda c: c.position):
            if used + c.tokens > budget:
                break
            chosen.append(c)
            used += c.tokens
    elif method == "relevance":
        # Lo habitual en RAG: los mas relevantes mientras quepan.
        chosen, used = [], 0
        for c in sorted(relevant, key=lambda c: (-c.relevance, c.position)):
            if used + c.tokens <= budget:
                chosen.append(c)
                used += c.tokens
    elif method == "mmr":
        chosen, used, left = [], 0, list(relevant)
        while True:
            fitting = [c for c in left if used + c.tokens <= budget]
            if not fitting:
                break

            def mmr(c: Candidate) -> float:
                penalty = max((overlap(c, s) for s in chosen), default=0.0)
                return mmr_lambda * c.relevance - (1 - mmr_lambda) * penalty

            best = max(fitting, key=lambda c: (mmr(c), -c.position))
            chosen.append(best)
            left.remove(best)
            used += best.tokens
    elif method == "knapsack":
        chosen = knapsack(relevant, budget, [_base(c, weights) for c in relevant])
    elif method == "aco":

        def gain(c: Candidate, chosen: list[Candidate]) -> float:
            penalty = max((overlap(c, s) for s in chosen), default=0.0)
            return _base(c, weights) - weights.redundancy * penalty

        chosen = _greedy(relevant, budget, gain)
        # Garantia de Lin y Bilmes: comparar con el mejor elemento suelto.
        single = max(
            (c for c in relevant if c.tokens <= budget),
            key=lambda c: _base(c, weights),
            default=None,
        )
        if single and _base(single, weights) > sum(gain(c, chosen[:i]) for i, c in
                                                   enumerate(chosen)):  # fmt: skip
            chosen = [single]
    else:
        raise ValueError(f"Metodo desconocido: {method}")
    return sorted(chosen, key=lambda c: c.position)


def knapsack(items: Sequence[Candidate], budget: int, values: Sequence[float]) -> list[Candidate]:
    """Mochila 0/1 exacta. Tiempo y espacio O(n·presupuesto). No penaliza redundancia."""
    best = np.zeros(budget + 1)
    keep = np.zeros((len(items), budget + 1), dtype=bool)
    for i, (item, value) in enumerate(zip(items, values, strict=True)):
        if item.tokens > budget or value <= 0:
            continue
        candidate = best[: budget + 1 - item.tokens] + value
        improved = candidate > best[item.tokens :]
        keep[i, item.tokens :] = improved
        best[item.tokens :] = np.where(improved, candidate, best[item.tokens :])
    chosen, capacity = [], budget
    for i in range(len(items) - 1, -1, -1):
        if keep[i, capacity]:
            chosen.append(items[i])
            capacity -= items[i].tokens
    return chosen
