"""Busca los fragmentos mas relevantes de un conjunto de documentos Silver."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from app.algorithms.bm25 import BM25
from app.algorithms.chunking import Chunk, Counter, Strategy, chunk, count_words
from app.algorithms.cosine import dense_cosine
from app.algorithms.inverted_index import InvertedIndex
from app.algorithms.ranking import rank, reciprocal_rank_fusion
from app.algorithms.tfidf import TfIdf
from app.core.exceptions import NotConfiguredError
from app.schemas.search import SearchMethod
from app.schemas.silver import SilverDocument


class Embedder(Protocol):
    """Modelo local opcional. El proyecto no incluye ninguno."""

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        """Matriz (textos, dimension)."""


@dataclass(frozen=True)
class Passage:
    document: SilverDocument
    chunk: Chunk

    @property
    def search_text(self) -> str:
        """El titulo y la ruta de encabezados ayudan a situar un fragmento suelto."""
        # El encabezado propio ya abre el texto en las secciones.
        path = [h for h in self.chunk.heading_path if not self.chunk.text.startswith(h)]
        return "\n".join(filter(None, [self.document.title, *path, self.chunk.text]))


@dataclass(frozen=True)
class Ranked:
    passage: Passage
    score: float
    ranks: dict[str, int]


class RelevanceSelector:
    def __init__(
        self,
        documents: Sequence[SilverDocument],
        strategy: Strategy,
        limit: int,
        embedder: Embedder | None = None,
        count: Counter = count_words,
    ):
        self.passages = [
            Passage(d, c) for d in documents for c in chunk(d.blocks, strategy, limit, count)
        ]
        texts = [p.search_text for p in self.passages]
        index = InvertedIndex(texts)
        self._tfidf = TfIdf(index)
        self._bm25 = BM25(index)
        self._embedder = embedder
        self._vectors = embedder.encode(texts) if embedder and texts else None

    def scores(self, query: str, method: SearchMethod) -> tuple[dict[int, float], dict]:
        """(puntuaciones, posiciones por metodo)."""
        if method == "tfidf":
            return self._single("tfidf", self._tfidf.scores(query))
        if method == "bm25":
            return self._single("bm25", self._bm25.scores(query))
        if method == "embeddings":
            if self._embedder is None:
                raise NotConfiguredError("No hay ningun modelo de embeddings configurado")
            return self._single("embeddings", self._semantic(query))
        lists = {
            "bm25": rank(self._bm25.scores(query)),
            "tfidf": rank(self._tfidf.scores(query)),
        }
        if self._embedder is not None:
            lists["embeddings"] = rank(self._semantic(query))
        return reciprocal_rank_fusion(list(lists.values())), lists

    @staticmethod
    def _single(name: str, scores: dict[int, float]) -> tuple[dict[int, float], dict]:
        return scores, {name: rank(scores)}

    def _semantic(self, query: str) -> dict[int, float]:
        if self._vectors is None or self._embedder is None:
            return {}
        values = dense_cosine(self._embedder.encode([query])[0], self._vectors)
        return {i: float(v) for i, v in enumerate(values) if v > 0}

    def relevance(self, query: str) -> dict[int, float]:
        """Entre 0 y 1: media de BM25 (dividido por su maximo) y del coseno TF-IDF."""
        bm25, cosine = self._bm25.scores(query), self._tfidf.scores(query)
        top = max(bm25.values(), default=0.0)
        return {
            p: (bm25.get(p, 0.0) / top if top else 0.0) / 2 + cosine.get(p, 0.0) / 2
            for p in bm25.keys() | cosine.keys()
        }

    def search(
        self, query: str, method: SearchMethod, top_k: int, extra_queries: Sequence[str] = ()
    ) -> tuple[list[Ranked], int]:
        """(mejores resultados, total de fragmentos con alguna coincidencia).

        Con `extra_queries`, cada consulta produce su propio orden y se fusionan con RRF.
        """
        scores, lists = self.scores(query, method)
        if extra_queries:
            rankings = [rank(scores)]
            for extra in extra_queries:
                more, _ = self.scores(extra, method)
                rankings.append(rank(more))
            scores = reciprocal_rank_fusion(rankings)
            lists = {"original": rankings[0], "reescritas": rank(
                reciprocal_rank_fusion(rankings[1:]))}  # fmt: skip
        places = {name: {p: i for i, p in enumerate(order, 1)} for name, order in lists.items()}
        best = [
            Ranked(
                self.passages[p],
                scores[p],
                {name: place[p] for name, place in places.items() if p in place},
            )
            for p in rank(scores)[:top_k]
        ]
        return best, len(scores)
