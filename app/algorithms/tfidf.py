"""TF-IDF con similitud coseno."""

import math
from collections import Counter

from app.algorithms.inverted_index import InvertedIndex
from app.algorithms.tokenization import terms


class TfIdf:
    """peso = (1 + ln tf) · (ln((1 + N) / (1 + df)) + 1), normalizado a longitud 1."""

    def __init__(self, index: InvertedIndex):
        self._index = index
        squares = [0.0] * index.size
        for term, postings in index.postings.items():
            idf = self._idf(term)
            for position, frequency in postings:
                squares[position] += (self._tf(frequency) * idf) ** 2
        self._norms = [math.sqrt(s) for s in squares]

    @staticmethod
    def _tf(frequency: int) -> float:
        return 1 + math.log(frequency)

    def _idf(self, term: str) -> float:
        return math.log((1 + self._index.size) / (1 + self._index.document_frequency(term))) + 1

    def scores(self, query: str) -> dict[int, float]:
        """Solo documentos con algun termino. Tiempo O(suma de listas de la consulta)."""
        weights = {t: self._tf(f) * self._idf(t) for t, f in Counter(terms(query)).items()}
        query_norm = math.sqrt(sum(w * w for w in weights.values()))
        totals: dict[int, float] = {}
        for term, weight in weights.items():
            idf = self._idf(term)
            for position, frequency in self._index.postings.get(term, ()):
                value = weight * self._tf(frequency) * idf
                totals[position] = totals.get(position, 0.0) + value
        return {p: v / (self._norms[p] * query_norm) for p, v in totals.items()}
