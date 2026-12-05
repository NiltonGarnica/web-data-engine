import asyncio

from fastapi import APIRouter

from app.api.dependencies import (
    BronzeDep,
    CatalogDep,
    GoldDep,
    LLMDep,
    PipelineDep,
    ScraperDep,
)
from app.api.routes.search import extract_and_process
from app.core.exceptions import DatabaseError
from app.services.llm import AnswerRequest, AnswerResponse, DraftRequest, DraftResponse

router = APIRouter(tags=["llm"])


@router.get("/health/llm")
async def llm_health(service: LLMDep) -> dict:
    """Configuracion y tokens consumidos. No hace ninguna llamada a la API."""
    return service.status()


@router.post("/answer")
async def answer(
    body: AnswerRequest,
    service: LLMDep,
    scraper: ScraperDep,
    bronze: BronzeDep,
    pipeline: PipelineDep,
    catalog: CatalogDep,
    gold: GoldDep,
) -> AnswerResponse:
    """Selecciona contexto (como /optimize-context) y Claude responde citando las fuentes."""
    if body.url is not None:
        silver_id = await extract_and_process(body.url, scraper, bronze, pipeline, catalog)
        body = body.model_copy(update={"silver_ids": [silver_id]})

    def run() -> AnswerResponse:
        response, context = service.answer(body)
        if body.store and context.references:
            record = gold.save_result(body, context, context.considered)
            response.gold_id = str(record.id)
            if catalog is not None:
                try:
                    catalog.record_gold(record)
                except DatabaseError:
                    pass  # el resultado ya esta en disco; scripts.sincronizar lo registra
        return response

    return await asyncio.to_thread(run)


@router.post("/datasets/drafts", status_code=201)
async def dataset_drafts(body: DraftRequest, service: LLMDep) -> DraftResponse:
    """Borradores de ejemplos de instruccion. No forman un dataset hasta revisarlos."""
    return await asyncio.to_thread(service.drafts, body)
