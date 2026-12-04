"""Indice invertido: termino -> documentos que lo contienen."""

from collections import Counter, defaultdict
from collections.abc import Sequence

from app.algorithms.tokenization import terms


class InvertedIndex:
    """Construccion O(total de terminos). Compartido por TF-IDF y BM25."""

    def __init__(self, texts: Sequence[str]):
        self.size = len(texts)
        self.lengths: list[int] = []
        self.postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for position, text in enumerate(texts):
            found = terms(text)
            self.lengths.append(len(found))
            for term, frequency in Counter(found).items():
                self.postings[term].append((position, frequency))

    def document_frequency(self, term: str) -> int:
        return len(self.postings.get(term, ()))
