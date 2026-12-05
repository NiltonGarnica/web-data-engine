"""Construye un contexto reducido y trazable para un LLM."""

import threading
import time
from collections import OrderedDict
from uuid import UUID

from app.core.injection import neutralize, scan
from app.medallion.bronze import BronzeStore
from app.medallion.pipeline import read_html
from app.optimization.context_optimizer import (
    DEFAULT_WEIGHTS,
    Candidate,
    Weights,
    make_candidate,
    select,
)
from app.optimization.relevance_selector import RelevanceSelector
from app.optimization.token_counter import ApproximateCounter, TokenCounter
from app.parsers.html_parser import parse_html
from app.schemas.context import ContextRequest, ContextResponse, Reference, TokenStages
from app.schemas.silver import SilverDocument
from app.services.search import SearchService


def header(number: int, document: SilverDocument, path: tuple[str, ...]) -> str:
    """Cabecera de cada fragmento: su coste cuenta dentro del presupuesto."""
    place = " > ".join(path) or (document.title or "")
    return f"[{number}] {place} ({document.url})"


class ContextService:
    def __init__(
        self, search: SearchService, bronze: BronzeStore, counter: TokenCounter | None = None
    ):
        self._search = search
        self._bronze = bronze
        self.counter = counter or ApproximateCounter()
        # Los documentos Silver no cambian: sus recuentos y su indice se pueden reutilizar.
        self._lock = threading.Lock()
        self._token_cache: dict[UUID, tuple[int, int, int]] = {}
        self._index_cache: OrderedDict[tuple, tuple[RelevanceSelector, list[int]]] = OrderedDict()

    def _document_tokens(self, document: SilverDocument) -> tuple[int, int, int]:
        """(HTML original, texto visible, limpio). Se calcula una vez por documento."""
        cached = self._token_cache.get(document.id)
        if cached is None:
            count = self.counter.count
            record = self._bronze.get(document.bronze_document_id)
            source = read_html(self._bronze, record)
            text = parse_html(source, record.final_url).text
            cached = (count(source), count(text), count(document.cleaned_text))
            if len(self._token_cache) > 50_000:
                self._token_cache.clear()
            self._token_cache[document.id] = cached
        return cached

    def _index(self, documents: list[SilverDocument], chunk_tokens: int):
        """Indice y coste en tokens de cada fragmento; no dependen de la pregunta."""
        key = (tuple(d.id for d in documents), chunk_tokens)
        with self._lock:
            if key in self._index_cache:
                self._index_cache.move_to_end(key)
                return self._index_cache[key]
        selector = RelevanceSelector(documents, "heading", chunk_tokens, count=self.counter.count)
        # Se reserva el peor caso de cabecera (numero de dos cifras).
        costs = [
            self.counter.count(f"{header(99, p.document, p.chunk.heading_path)}\n{p.chunk.text}")
            for p in selector.passages
        ]
        with self._lock:
            self._index_cache[key] = (selector, costs)
            while len(self._index_cache) > 8:
                self._index_cache.popitem(last=False)
        return selector, costs

    def _stages(self, documents: list[SilverDocument], everything: list[SilverDocument]) -> dict:
        totals = [self._document_tokens(d) for d in everything]
        return {
            "raw_html": sum(t[0] for t in totals),
            "visible_text": sum(t[1] for t in totals),
            "cleaned": sum(t[2] for t in totals),
            "deduplicated": sum(self._document_tokens(d)[2] for d in documents),
        }

    def choose(
        self,
        request: ContextRequest,
        documents: list[SilverDocument],
        weights: Weights = DEFAULT_WEIGHTS,
    ) -> tuple[RelevanceSelector, list[Candidate], int]:
        """(indice, elegidos, numero de candidatos). Sin E/S: se puede evaluar aparte."""
        selector, costs = self._index(documents, request.chunk_tokens)
        relevance = selector.relevance(request.query)
        candidates = [
            make_candidate(
                position,
                passage.chunk.text,
                costs[position],
                relevance.get(position, 0.0),
                passage.document.quality.score,
            )
            for position, passage in enumerate(selector.passages)
        ]
        chosen = select(candidates, request.budget_tokens, request.method, weights)
        return selector, chosen, len(candidates)

    def build(self, request: ContextRequest) -> ContextResponse:
        start = time.perf_counter()
        documents = self._search.scope(request.silver_ids, request.include_duplicates)
        everything = self._search.scope(request.silver_ids, include_duplicates=True)
        selector, chosen, candidates = self.choose(request, documents)
        parts, references = [], []
        for number, item in enumerate(chosen, start=1):
            passage = selector.passages[item.position]
            path = passage.chunk.heading_path
            parts.append(
                f"{header(number, passage.document, path)}\n{neutralize(passage.chunk.text)}"
            )
            references.append(
                Reference(
                    number=number,
                    silver_id=passage.document.id,
                    bronze_id=passage.document.bronze_document_id,
                    url=passage.document.url,
                    title=passage.document.title,
                    heading_path=list(path),
                    block_positions=list(passage.chunk.positions),
                    tokens=item.tokens,
                    relevance=round(item.relevance, 4),
                    injection_flags=scan(passage.chunk.text),
                )
            )
        context = "\n\n".join(parts)
        whole = _whole(documents)
        whole_used = False
        # Las cabeceras cuestan tokens: si todo cabe y sale mas barato, se envia completo.
        limit = min(request.budget_tokens, self.counter.count(context) or request.budget_tokens)
        if documents and self.counter.count(whole) <= limit:
            context, whole_used = whole, True
            references = [
                Reference(
                    number=i,
                    silver_id=d.id,
                    bronze_id=d.bronze_document_id,
                    url=d.url,
                    title=d.title,
                    heading_path=[],
                    block_positions=list(range(len(d.blocks))),
                    tokens=self.counter.count(d.cleaned_text),
                    relevance=1.0,
                    injection_flags=scan(d.cleaned_text),
                )  # fmt: skip
                for i, d in enumerate(documents, start=1)
            ]
        stages = self._stages(documents, everything)
        selected = self.counter.count(context)
        return ContextResponse(
            query=request.query,
            method=request.method,
            budget_tokens=request.budget_tokens,
            context=context,
            references=references,
            tokens=TokenStages(
                **stages,
                selected=selected,
                reduction_vs_html=_reduction(stages["raw_html"], selected),
                reduction_vs_cleaned=_reduction(stages["cleaned"], selected),
            ),
            token_counter=self.counter.name,
            exact_tokens=self.counter.exact,
            candidates=candidates,
            whole_documents=whole_used,
            considered=[d.id for d in documents],
            injection_warnings=sum(bool(r.injection_flags) for r in references),
            processing_ms=round((time.perf_counter() - start) * 1000, 2),
        )


def _whole(documents: list[SilverDocument]) -> str:
    return "\n\n".join(
        f"[{i}] {d.title or ''} ({d.url})\n{neutralize(d.cleaned_text)}"
        for i, d in enumerate(documents, 1)
    )


def _reduction(before: int, after: int) -> float:
    return round(1 - after / before, 4) if before else 0.0
