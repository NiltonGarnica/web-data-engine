"""Okapi BM25."""

import math

from app.algorithms.inverted_index import InvertedIndex
from app.algorithms.tokenization import terms


class BM25:
    """k1 limita el efecto de repetir un termino; b penaliza los documentos largos."""

    def __init__(self, index: InvertedIndex, k1: float = 1.5, b: float = 0.75):
        if k1 < 0 or not 0 <= b <= 1:
            raise ValueError("k1 debe ser >= 0 y b estar entre 0 y 1")
        self._index = index
        self._k1 = k1
        self._b = b
        self._average = sum(index.lengths) / index.size if index.size else 0.0

    def _idf(self, term: str) -> float:
        # El 1 + evita valores negativos con terminos muy comunes.
        df = self._index.document_frequency(term)
        return math.log(1 + (self._index.size - df + 0.5) / (df + 0.5))

    def scores(self, query: str) -> dict[int, float]:
        """Tiempo O(suma de listas de la consulta)."""
        totals: dict[int, float] = {}
        for term in dict.fromkeys(terms(query)):
            idf = self._idf(term)
            for position, frequency in self._index.postings.get(term, ()):
                length = self._index.lengths[position] / self._average
                saturation = frequency + self._k1 * (1 - self._b + self._b * length)
                value = idf * frequency * (self._k1 + 1) / saturation
                totals[position] = totals.get(position, 0.0) + value
        return totals
