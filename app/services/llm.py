"""Funciones del motor que usan Claude. Ninguna se ejecuta si el LLM no esta configurado."""

import json
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, Field

from app.algorithms.chunking import chunk
from app.core.exceptions import NotConfiguredError
from app.core.injection import neutralize
from app.llm.client import StructuredLLM
from app.llm.tasks import answer_question, draft_examples, judge_answer, rewrite_query
from app.medallion.storage import write_atomic
from app.schemas.context import ContextRequest, Reference
from app.schemas.search import SearchRequest, SearchResponse
from app.services.context import ContextService
from app.services.search import SearchService


class AnswerRequest(ContextRequest):
    judge: bool = Field(False, description="Ademas, evaluar la respuesta (una llamada mas)")


class AnswerResponse(BaseModel):
    query: str
    answer: str
    citations: list[int]
    insufficient_context: bool
    references: list[Reference] = Field(description="Solo las fuentes citadas")
    context_tokens: int
    judgement: dict | None = None
    model: str
    injection_warnings: int
    gold_id: str | None = None
    processing_ms: float
    notice: str = "Respuesta generada por un modelo: comprueba las fuentes citadas."


class DraftRequest(BaseModel):
    silver_ids: list[str] | None = Field(None, max_length=200)
    max_fragments: int = Field(10, ge=1, le=50)
    per_fragment: int = Field(2, ge=1, le=5)
    fragment_tokens: int = Field(400, ge=50, le=2000)


class DraftResponse(BaseModel):
    id: str
    path: str
    drafts: list[dict]
    fragments_used: int
    notice: str = (
        "Borradores sin revisar. Corrige o descarta cada uno y crea el dataset con "
        "POST /datasets (kind instruction) y verified=true solo tras revisarlos."
    )


class LLMService:
    def __init__(
        self,
        llm: StructuredLLM | None,
        model: str,
        judge_model: str,
        search: SearchService,
        context: ContextService,
        data_directory: Path,
    ):
        self.llm = llm
        self.model = model
        self.judge_model = judge_model
        self._search = search
        self._context = context
        self._drafts = Path(data_directory) / "datasets" / "_drafts"

    @property
    def enabled(self) -> bool:
        return self.llm is not None

    def _require(self) -> StructuredLLM:
        if self.llm is None:
            raise NotConfiguredError("Claude no esta activado: LLM_ENABLED=true en .env")
        return self.llm

    def status(self) -> dict:
        usage = self.llm.usage if self.llm else None
        return {
            "enabled": self.enabled,
            "model": self.model,
            "judge_model": self.judge_model,
            "calls": usage.calls if usage else 0,
            "input_tokens": usage.input_tokens if usage else 0,
            "output_tokens": usage.output_tokens if usage else 0,
            "by_model": usage.by_model if usage else {},
        }

    def search(self, request: SearchRequest) -> SearchResponse:
        extra = []
        if request.rewrite:
            extra = rewrite_query(self._require(), self.model, request.query)
        return self._search.search(request, extra)

    def answer(self, request: AnswerRequest) -> tuple[AnswerResponse, object]:
        """Selecciona contexto y responde citando. Devuelve tambien el contexto completo."""
        llm = self._require()
        start = time.perf_counter()
        context = self._context.build(request)
        if not context.references:
            # Sin fuentes no se llama al modelo: no hay nada en que basar la respuesta.
            empty = AnswerResponse(
                query=request.query,
                answer="No encontré fragmentos relacionados con la pregunta en los documentos.",
                citations=[], insufficient_context=True, references=[], context_tokens=0,
                model=self.model, injection_warnings=0,
                processing_ms=round((time.perf_counter() - start) * 1000, 2),
            )  # fmt: skip
            return empty, context
        result = answer_question(
            llm, self.model, request.query, context.context, len(context.references)
        )
        judgement = None
        if request.judge:
            judgement = judge_answer(
                llm, self.judge_model, request.query, context.context, result.answer
            ).model_dump()
        cited = [r for r in context.references if r.number in result.citations]
        response = AnswerResponse(
            query=request.query,
            answer=result.answer,
            citations=result.citations,
            insufficient_context=result.insufficient_context,
            references=cited,
            context_tokens=context.tokens.selected,
            judgement=judgement,
            model=self.model,
            injection_warnings=context.injection_warnings,
            processing_ms=round((time.perf_counter() - start) * 1000, 2),
        )
        return response, context

    def drafts(self, request: DraftRequest) -> DraftResponse:
        """Borradores de instrucciones a partir de fragmentos Silver, para revision humana."""
        llm = self._require()
        from uuid import UUID

        ids = [UUID(i) for i in request.silver_ids] if request.silver_ids else None
        documents = self._search.scope(ids, include_duplicates=False)
        counter = self._context.counter.count
        fragments = [
            (document, piece)
            for document in documents
            for piece in chunk(document.blocks, "heading", request.fragment_tokens, counter)
            if len(piece.text.split()) >= 40
        ][: request.max_fragments]
        drafts = []
        for document, piece in fragments:
            for example in draft_examples(
                llm, self.model, neutralize(piece.text), request.per_fragment
            ):
                drafts.append(
                    {
                        **example.model_dump(),
                        "source": document.url,
                        "silver_id": str(document.id),
                        "block_positions": list(piece.positions),
                        "verified": False,
                        "generated_by": self.model,
                    }
                )
        draft_id = f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{uuid4().hex[:6]}"
        path = self._drafts / f"{draft_id}.jsonl"
        write_atomic(
            path, "".join(json.dumps(d, ensure_ascii=False) + "\n" for d in drafts).encode()
        )
        return DraftResponse(
            id=draft_id,
            path=f"datasets/_drafts/{draft_id}.jsonl",
            drafts=drafts,
            fragments_used=len(fragments),
        )
