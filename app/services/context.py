"""Construye un contexto reducido y trazable para un LLM."""

import time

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

    def _stages(self, documents: list[SilverDocument], everything: list[SilverDocument]) -> dict:
        count = self.counter.count
        html = text = 0
        for document in everything:
            record = self._bronze.get(document.bronze_document_id)
            source = read_html(self._bronze, record)
            html += count(source)
            text += count(parse_html(source, record.final_url).text)
        return {
            "raw_html": html,
            "visible_text": text,
            "cleaned": sum(count(d.cleaned_text) for d in everything),
            "deduplicated": sum(count(d.cleaned_text) for d in documents),
        }

    def choose(
        self,
        request: ContextRequest,
        documents: list[SilverDocument],
        weights: Weights = DEFAULT_WEIGHTS,
    ) -> tuple[RelevanceSelector, list[Candidate], int]:
        """(indice, elegidos, numero de candidatos). Sin E/S: se puede evaluar aparte."""
        selector = RelevanceSelector(
            documents, "heading", request.chunk_tokens, count=self.counter.count
        )
        relevance = selector.relevance(request.query)
        candidates = []
        for position, passage in enumerate(selector.passages):
            text = passage.chunk.text
            # Se reserva el peor caso de cabecera (numero de dos cifras).
            cost = self.counter.count(f"{header(99, passage.document, passage.chunk.heading_path)}"
                                      f"\n{text}")  # fmt: skip
            candidates.append(
                make_candidate(
                    position,
                    text,
                    cost,
                    relevance.get(position, 0.0),
                    passage.document.quality.score,
                )  # fmt: skip
            )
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
            parts.append(f"{header(number, passage.document, path)}\n{passage.chunk.text}")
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
            processing_ms=round((time.perf_counter() - start) * 1000, 2),
        )


def _whole(documents: list[SilverDocument]) -> str:
    return "\n\n".join(
        f"[{i}] {d.title or ''} ({d.url})\n{d.cleaned_text}" for i, d in enumerate(documents, 1)
    )


def _reduction(before: int, after: int) -> float:
    return round(1 - after / before, 4) if before else 0.0
