"""Panel web: paginas Jinja2 y fragmentos HTMX sobre los mismos servicios que la API."""

import asyncio
import json
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from app.api.dependencies import (
    BronzeDep,
    CatalogDep,
    ContextDep,
    DatasetsDep,
    GoldDep,
    LLMDep,
    PipelineDep,
    ScraperDep,
    SearchDep,
    TasksDep,
)
from app.api.routes.benchmark import _reports
from app.benchmark.runner import run_benchmark
from app.core.exceptions import EngineError
from app.medallion.pipeline import read_html, store_bronze
from app.parsers.html_parser import parse_html
from app.schemas.benchmark import BenchmarkConfig
from app.schemas.context import ContextRequest
from app.schemas.datasets import DocumentDatasetRequest
from app.schemas.silver import CleaningRules
from app.services.analytics import collect
from app.services.llm import AnswerRequest

TEMPLATES = Jinja2Templates(directory=Path(__file__).resolve().parents[1] / "templates")


def spanish_number(value: float | int | None, decimals: int = 0) -> str:
    """1234567.891 -> 1.234.567,89"""
    if value is None:
        return "—"
    return f"{value:,.{decimals}f}".translate(str.maketrans(",.", ".,"))


TEMPLATES.env.filters["num"] = spanish_number
ENGINES = ["pandas", "polars_eager", "polars_lazy", "polars_streaming"]
MAX_SOURCE_CHARS = 20_000


def same_origin(request: Request) -> None:
    """Las acciones exigen la cabecera que envia HTMX: un formulario de otra web no puede
    anadirla sin permiso CORS, asi que no puede lanzar extracciones en nombre del usuario."""
    if request.headers.get("x-requested-with") != "web-data-engine":
        raise HTTPException(403, "Peticion no originada en el panel")
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "Origen no permitido")


router = APIRouter(prefix="/ui", include_in_schema=False)
actions = APIRouter(prefix="/ui", include_in_schema=False, dependencies=[Depends(same_origin)])


def page(request: Request, name: str, active: str, title: str, subtitle: str = "", **values):
    return TEMPLATES.TemplateResponse(
        request,
        name,
        {"active": active, "title": title, "subtitle": subtitle, **values},
    )


def fragment(request: Request, name: str, **values):
    return TEMPLATES.TemplateResponse(request, name, values)


def chart(kind: str, labels: list, datasets: list[dict], options: dict | None = None) -> str:
    """JSON para un <script type="application/json">. Se escapa "<" para que un dato
    nunca pueda cerrar la etiqueta."""
    text = json.dumps(
        {"type": kind, "data": {"labels": labels, "datasets": datasets}, "options": options or {}}
    )
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


# ---------- Extraer ----------


@router.get("", response_class=HTMLResponse)
async def scraping_page(request: Request, bronze: BronzeDep):
    recent = (await asyncio.to_thread(bronze.list, 15, 0)).items
    return page(
        request,
        "scraping.html",
        "/ui",
        "Extraer páginas",
        "Descarga páginas con Lightpanda, guarda el original en Bronze y, si quieres, "
        "lo limpia en Silver.",
        recent=recent,
    )


@router.get("/partials/browser", response_class=HTMLResponse)
async def browser_status(request: Request, scraper: ScraperDep):
    try:
        info, error = await scraper.browsers.health(), None
    except EngineError as exc:
        info, error = None, str(exc)
    return fragment(request, "partials/browser.html", info=info, error=error)


@actions.post("/scrape", response_class=HTMLResponse)
async def scrape(
    request: Request,
    scraper: ScraperDep,
    bronze: BronzeDep,
    pipeline: PipelineDep,
    catalog: CatalogDep,
    urls: str = Form(..., max_length=60_000),
    process: bool = Form(False),
):
    lines = [u.strip() for u in urls.splitlines() if u.strip()]
    if not 1 <= len(lines) <= 50:
        return fragment(
            request, "partials/message.html", text="Escribe entre 1 y 50 URL, una por línea."
        )
    rows = []
    for result in await scraper.scrape_many(lines):
        await store_bronze(bronze, result, catalog)
        silver = None
        if process and result.bronze_id:
            try:
                silver = await asyncio.to_thread(
                    pipeline.process, result.bronze_id, CleaningRules()
                )
            except EngineError as exc:
                result.warnings.append(exc.code)
        rows.append({"result": result, "silver": silver})
    return fragment(request, "partials/scrape_results.html", rows=rows)


# ---------- Medallion ----------


def _tokens_for(document_id: UUID, bronze, silver_store, gold, counter):
    record = bronze.get(document_id)
    html = read_html(bronze, record)
    versions = silver_store.list(1, 0, document_id).items
    silver = silver_store.get(versions[0].id) if versions else None
    results = [
        g
        for g in (gold.get_result(i) for i in gold.result_ids())
        if any(r.bronze_id == document_id for r in g.references)
    ]
    latest_gold = max(results, key=lambda g: g.created_at) if results else None
    stages = [
        ("HTML original", "raw", counter.count(html), len(html.encode())),
        ("Texto visible", "bronze", counter.count(parse_html(html, record.final_url).text), None),
    ]
    if silver:
        stages.append(
            (
                "Silver",
                "silver",
                counter.count(silver.cleaned_text),
                len(silver.cleaned_text.encode()),
            )
        )
    if latest_gold:
        stages.append(
            (
                "Gold (último contexto)",
                "gold",
                latest_gold.tokens.selected,
                len(latest_gold.context.encode()),
            )
        )
    top = max(s[2] for s in stages) or 1
    return (
        record,
        html,
        silver,
        latest_gold,
        [
            {
                "label": label,
                "layer": layer,
                "tokens": tokens,
                "bytes": size,
                "width": max(tokens / top * 100, 0.4),
            }
            for label, layer, tokens, size in stages
        ],
    )


@router.get("/medallion", response_class=HTMLResponse)
async def medallion_page(
    request: Request, bronze: BronzeDep, gold: GoldDep, context: ContextDep, id: UUID | None = None
):
    documents = (await asyncio.to_thread(bronze.list, 100, 0)).items
    selected = id or (documents[0].id if documents else None)
    data = None
    if selected:
        silver_store = request.app.state.silver
        record, html, silver, latest, stages = await asyncio.to_thread(
            _tokens_for, selected, bronze, silver_store, gold, context.counter
        )
        data = {
            "record": record,
            "source": html[:MAX_SOURCE_CHARS],
            "truncated": len(html) > MAX_SOURCE_CHARS,
            "silver": silver,
            "gold": latest,
            "stages": stages,
        }
    return page(
        request,
        "medallion.html",
        "/ui/medallion",
        "Medallion",
        "El mismo documento en cada capa: original, limpio y seleccionado para un LLM.",
        documents=documents,
        selected=selected,
        data=data,
    )


@actions.post("/process/{document_id}", response_class=HTMLResponse)
async def process(document_id: UUID, pipeline: PipelineDep):
    await asyncio.to_thread(pipeline.process, document_id, CleaningRules())
    return RedirectResponse(
        f"/ui/medallion?id={document_id}",
        status_code=303,
        headers={"HX-Redirect": f"/ui/medallion?id={document_id}"},
    )


# ---------- Contexto ----------


@router.get("/context", response_class=HTMLResponse)
async def context_page(
    request: Request, search: SearchDep, llm: LLMDep, silver_id: UUID | None = None
):
    documents = await asyncio.to_thread(search.scope, None, False)
    return page(
        request,
        "context.html",
        "/ui/context",
        "Contexto para un LLM",
        "Elige una pregunta y un presupuesto de tokens; el motor selecciona los "
        "fragmentos que mejor la responden y conserva su origen.",
        documents=documents,
        silver_id=silver_id,
        llm_enabled=llm.enabled,
    )


@actions.post("/context", response_class=HTMLResponse)
async def build_context(
    request: Request,
    service: ContextDep,
    gold: GoldDep,
    query: str = Form(..., min_length=1, max_length=1000),
    budget_tokens: int = Form(800, ge=50, le=200_000),
    method: str = Form("mmr"),
    silver_id: str = Form(""),
):
    try:
        body = ContextRequest(
            query=query,
            budget_tokens=budget_tokens,
            method=method,
            silver_ids=[UUID(silver_id)] if silver_id else None,
        )
    except ValueError:
        return fragment(request, "partials/message.html", text="Revisa la pregunta y el método.")

    def run():
        response = service.build(body)
        response.gold_id = gold.save_result(body, response, response.considered).id
        return response

    response = await asyncio.to_thread(run)
    stages = response.tokens
    top = max(stages.raw_html, 1)
    bars = [
        (label, layer, value, max(value / top * 100, 0.4))
        for label, layer, value in [
            ("HTML original", "raw", stages.raw_html),
            ("Texto visible", "bronze", stages.visible_text),
            ("Silver", "silver", stages.cleaned),
            ("Seleccionado", "gold", stages.selected),
        ]
    ]
    return fragment(request, "partials/context_result.html", response=response, bars=bars)


# ---------- Analitica ----------


@router.get("/analytics", response_class=HTMLResponse)
async def analytics_page(
    request: Request, bronze: BronzeDep, search: SearchDep, gold: GoldDep, catalog: CatalogDep
):
    try:
        data = await asyncio.to_thread(collect, bronze, search, gold, catalog)
    except EngineError as exc:
        return page(request, "message_page.html", "/ui/analytics", "Analítica", text=str(exc))
    charts = {
        "domains": chart(
            "bar",
            [d.name for d in data.domains],
            [{"label": "Documentos", "key": "silver", "data": [d.count for d in data.domains]}],
            {"indexAxis": "y", "plugins": {"legend": {"display": False}}},
        ),
        "http": chart(
            "bar",
            [d.name for d in data.http_status],
            [{"label": "Documentos", "key": "bronze", "data": [d.count for d in data.http_status]}],
            {"plugins": {"legend": {"display": False}}},
        ),
    }
    if data.extraction:
        errors = data.extraction["errors"]
        charts["errors"] = chart(
            "bar",
            [e["name"] for e in errors],
            [{"label": "Extracciones", "key": "gold", "data": [e["count"] for e in errors]}],
            {"plugins": {"legend": {"display": False}}},
        )
    return page(
        request,
        "analytics.html",
        "/ui/analytics",
        "Analítica",
        "Estado de la colección: qué se ha extraído, qué falta procesar y con qué calidad.",
        data=data,
        charts=charts,
    )


# ---------- Benchmark ----------


def _benchmark_charts(report, size):
    rows = [r for r in report.results if r.size == size]
    operations = list(dict.fromkeys(r.operation for r in rows))
    found = {(r.operation, r.engine): r for r in rows}
    engines = [e for e in ENGINES if any(r.engine == e for r in rows)]

    def series(value):
        return [
            {"label": e, "key": e, "data": [value(found.get((o, e))) for o in operations]}
            for e in engines
        ]

    def warm(r):
        return round(r.warm.median_ms, 3) if r and r.warm else None

    def memory(r):
        if r and r.peak_rss_bytes and r.baseline_rss_bytes:
            return round((r.peak_rss_bytes - r.baseline_rss_bytes) / 1e6, 1)
        return None

    scale = {
        "scales": {
            "x": {"type": "logarithmic", "title": {"display": True, "text": "ms (escala log)"}}
        },
        "indexAxis": "y",
    }
    return (
        operations,
        engines,
        found,
        {
            "time": chart("bar", operations, series(warm), scale),
            "memory": chart(
                "bar",
                operations,
                series(memory),
                {"indexAxis": "y", "scales": {"x": {"title": {"display": True, "text": "MB"}}}},
            ),
        },
    )


@router.get("/benchmark", response_class=HTMLResponse)
async def benchmark_page(request: Request, report_id: UUID | None = None, size: int | None = None):
    folder = request.app.state.settings.data_directory / "benchmarks"
    reports = await asyncio.to_thread(_reports, folder)
    report = next((r for r in reports if r.id == report_id), reports[0] if reports else None)
    values = {"reports": reports, "report": report}
    if report:
        sizes = sorted({r.size for r in report.results if r.status != "skipped"}) or [0]
        chosen = size if size in sizes else sizes[-1]
        operations, engines, found, charts = _benchmark_charts(report, chosen)
        values.update(
            sizes=sizes,
            size=chosen,
            operations=operations,
            engines=engines,
            found=found,
            charts=charts,
        )
    return page(
        request,
        "benchmark.html",
        "/ui/benchmark",
        "Benchmark",
        "Pandas frente a Polars con los mismos datos; solo se comparan tiempos de "
        "resultados equivalentes.",
        **values,
    )


@actions.post("/benchmark", response_class=HTMLResponse)
async def start_benchmark(request: Request, tasks: TasksDep, size: int = Form(10_000)):
    if size not in (1_000, 10_000, 100_000):
        return fragment(request, "partials/message.html", text="Elige 1.000, 10.000 o 100.000.")
    config = BenchmarkConfig(sizes=[size], cold_processes=1)
    root = request.app.state.settings.data_directory / "benchmarks"

    async def work(progress):
        return {"id": str((await asyncio.to_thread(run_benchmark, config, root, progress)).id)}

    try:
        task = tasks.submit("benchmark", work, exclusive=True)
    except EngineError as exc:
        return fragment(request, "partials/message.html", text=str(exc))
    return fragment(request, "partials/task.html", task=task)


@router.get("/partials/task/{task_id}", response_class=HTMLResponse)
async def task_status(request: Request, task_id: UUID, tasks: TasksDep):
    return fragment(request, "partials/task.html", task=tasks.get(task_id))


# ---------- Datasets ----------


@router.get("/datasets", response_class=HTMLResponse)
async def datasets_page(request: Request, datasets: DatasetsDep):
    items = await asyncio.to_thread(datasets.store.list)
    return page(
        request,
        "datasets.html",
        "/ui/datasets",
        "Datasets",
        "Convierte documentos limpios en un dataset versionado. Entrenamiento, validación "
        "y prueba nunca comparten fuente ni textos casi iguales.",
        items=items,
    )


def _document_request(form) -> DocumentDatasetRequest:
    return DocumentDatasetRequest(
        name=form.get("name", ""),
        description=form.get("description", ""),
        unit=form.get("unit", "chunk"),
        chunk_tokens=int(form.get("chunk_tokens") or 300),
        filters={
            "min_quality": float(form.get("min_quality") or 0),
            "min_words": int(form.get("min_words") or 20),
            "include_duplicates": form.get("include_duplicates") == "true",
        },
        rights={"license": form.get("license", ""), "confirmed": form.get("confirmed") == "true"},
        group_by=form.get("group_by", "source"),
    )


async def _parse(request: Request):
    form = await request.form()
    try:
        return _document_request(form), None
    except (ValidationError, ValueError) as exc:
        errors = exc.errors() if isinstance(exc, ValidationError) else [{"msg": str(exc)}]
        return None, "; ".join(e["msg"].removeprefix("Value error, ") for e in errors[:3])


@actions.post("/datasets/preview", response_class=HTMLResponse)
async def dataset_preview(request: Request, datasets: DatasetsDep):
    body, error = await _parse(request)
    if error:
        return fragment(request, "partials/message.html", text=error)
    data = await asyncio.to_thread(datasets.preview, body)
    return fragment(request, "partials/dataset_preview.html", data=data)


@actions.post("/datasets", response_class=HTMLResponse)
async def dataset_create(request: Request, datasets: DatasetsDep):
    body, error = await _parse(request)
    if error:
        return fragment(request, "partials/message.html", text=error)
    manifest = await asyncio.to_thread(datasets.create, body)
    return fragment(request, "partials/dataset_created.html", manifest=manifest)


# ---------- Respuestas con Claude ----------


@actions.post("/answer", response_class=HTMLResponse)
async def answer_with_claude(
    request: Request,
    llm: LLMDep,
    query: str = Form(..., min_length=1, max_length=1000),
    budget_tokens: int = Form(800, ge=50, le=200_000),
    method: str = Form("mmr"),
    silver_id: str = Form(""),
):
    if not llm.enabled:
        return fragment(
            request,
            "partials/message.html",
            text="Claude no está activado: pon LLM_ENABLED=true en .env.",
        )
    try:
        body = AnswerRequest(
            query=query,
            budget_tokens=budget_tokens,
            method=method,
            store=False,
            silver_ids=[UUID(silver_id)] if silver_id else None,
        )
    except ValueError:
        return fragment(request, "partials/message.html", text="Revisa la pregunta y el método.")
    try:
        response, _ = await asyncio.to_thread(llm.answer, body)
    except EngineError as exc:
        return fragment(request, "partials/message.html", text=str(exc))
    return fragment(request, "partials/answer_result.html", response=response)
