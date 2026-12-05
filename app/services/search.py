"""Busqueda sobre la capa Silver."""

import threading
import time
from collections.abc import Sequence
from uuid import UUID

from app.algorithms.tokenization import terms
from app.medallion.silver import SilverStore
from app.optimization.relevance_selector import Embedder, RelevanceSelector
from app.schemas.search import SearchHit, SearchRequest, SearchResponse
from app.schemas.silver import SilverDocument


def current_versions(documents: Sequence[SilverDocument]) -> list[SilverDocument]:
    """Ultima version de cada documento Bronze."""
    latest = {d.bronze_document_id: d for d in sorted(documents, key=lambda d: d.created_at)}
    return list(latest.values())


class SearchService:
    """Guarda el ultimo indice: los documentos Silver no cambian, solo se anaden."""

    def __init__(self, silver: SilverStore, embedder: Embedder | None = None):
        self._silver = silver
        self._embedder = embedder
        self._lock = threading.Lock()
        self._cache: tuple[tuple, RelevanceSelector] | None = None

    def scope(
        self, silver_ids: Sequence[UUID] | None, include_duplicates: bool
    ) -> list[SilverDocument]:
        """Documentos indicados tal cual; si no hay, la ultima version de cada uno."""
        if silver_ids:
            return [self._silver.get(i) for i in dict.fromkeys(silver_ids)]
        documents = current_versions([self._silver.get(i) for i in self._silver.ids()])
        return documents if include_duplicates else self._without_copies(documents)

    def _selector(self, request: SearchRequest) -> RelevanceSelector:
        ids = tuple(sorted(request.silver_ids or self._silver.ids()))
        key = (ids, bool(request.silver_ids), request.include_duplicates,
               request.chunk_strategy, request.chunk_words)  # fmt: skip
        with self._lock:
            if self._cache is None or self._cache[0] != key:
                documents = self.scope(request.silver_ids, request.include_duplicates)
                selector = RelevanceSelector(
                    documents, request.chunk_strategy, request.chunk_words, self._embedder
                )
                self._cache = (key, selector)
            return self._cache[1]

    @staticmethod
    def _without_copies(documents: list[SilverDocument]) -> list[SilverDocument]:
        """Omite copias exactas; las parecidas pueden aportar algo distinto."""
        seen: set[str] = set()
        return [d for d in documents if not (d.text_hash in seen or seen.add(d.text_hash))]

    def search(self, request: SearchRequest, extra_queries: Sequence[str] = ()) -> SearchResponse:
        """`extra_queries`: consultas alternativas (por ejemplo, reescritas por Claude)."""
        start = time.perf_counter()
        selector = self._selector(request)
        indexed = time.perf_counter()
        ranked, matched = selector.search(
            request.query, request.method, request.top_k, extra_queries
        )
        finished = time.perf_counter()
        warnings = [] if terms(request.query) or extra_queries else ["no_searchable_terms"]
        return SearchResponse(
            query=request.query,
            method=request.method,
            documents=len({p.document.id for p in selector.passages}),
            chunks=len(selector.passages),
            matched=matched,
            hits=[
                SearchHit(
                    position=i,
                    score=round(r.score, 6),
                    text=r.passage.chunk.text,
                    words=r.passage.chunk.size,
                    heading_path=list(r.passage.chunk.heading_path),
                    silver_id=r.passage.document.id,
                    bronze_id=r.passage.document.bronze_document_id,
                    url=r.passage.document.url,
                    title=r.passage.document.title,
                    block_positions=list(r.passage.chunk.positions),
                    ranks=r.ranks,
                )
                for i, r in enumerate(ranked, start=1)
            ],
            index_ms=round((indexed - start) * 1000, 2),
            search_ms=round((finished - indexed) * 1000, 2),
            warnings=warnings,
            rewritten_queries=list(extra_queries),
        )
