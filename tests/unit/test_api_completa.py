import asyncio
import time
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.exceptions import BusyError, DocumentNotFoundError, FetchError
from app.main import app
from app.medallion.bronze import BronzeStore
from app.medallion.gold import GoldStore
from app.medallion.pipeline import ProcessingPipeline
from app.medallion.silver import SilverStore
from app.parsers.html_parser import parse_html
from app.schemas.scraping import ScrapeResult
from app.schemas.silver import CleaningRules
from app.services.search import SearchService
from app.services.tasks import TaskManager


async def wait(manager, task_id):
    for _ in range(200):
        info = manager.get(task_id)
        if info.finished_at:
            return info
        await asyncio.sleep(0.01)
    raise AssertionError("no termino")


async def test_trabajos_en_segundo_plano():
    manager = TaskManager(keep=3)

    async def ok(progress):
        progress("mitad")
        return {"total": 1}

    async def fails(progress):
        raise FetchError("red")

    async def crashes(progress):
        raise RuntimeError("secreto interno")

    done = await wait(manager, manager.submit("a", ok).id)
    assert (done.status, done.result, done.progress) == ("succeeded", {"total": 1}, ["mitad"])
    failed = await wait(manager, manager.submit("a", fails).id)
    assert failed.status == "failed" and failed.error["code"] == "fetch_error"
    crashed = await wait(manager, manager.submit("a", crashes).id)
    assert crashed.error == {"code": "internal_error", "message": "Error"}
    for _ in range(3):
        await wait(manager, manager.submit("a", ok).id)
    with pytest.raises(DocumentNotFoundError):
        manager.get(done.id)  # los terminados antiguos se descartan
    await manager.close()


async def test_exclusivo_y_cierre():
    manager = TaskManager()
    gate = asyncio.Event()

    async def slow(progress):
        await gate.wait()

    first = manager.submit("bench", slow, exclusive=True)
    with pytest.raises(BusyError):
        manager.submit("bench", slow, exclusive=True)
    manager.submit("otro", slow)  # otro tipo si puede
    gate.set()
    await wait(manager, first.id)
    await wait(manager, manager.submit("bench", slow, exclusive=True).id)
    blocked = manager.submit("bloqueado", lambda p: asyncio.sleep(60))
    await manager.close()
    assert manager.get(blocked.id).status in {"queued", "running", "failed"}


def scraped(url, body):
    html = f"<html lang=es><head><title>T</title></head><body>{body}</body></html>"
    return ScrapeResult(
        url=url, final_url=url, status="success", http_status=200, content_type="text/html",
        raw_body=html.encode(), rendered_html=html, document=parse_html(html, url),
        started_at=datetime.now(UTC), duration_ms=12,
    )  # fmt: skip


@pytest.fixture
def client(tmp_path):
    with TestClient(app) as test_client:
        state = app.state
        state.settings = Settings(_env_file=None, data_directory=tmp_path)
        state.bronze, state.silver = BronzeStore(tmp_path), SilverStore(tmp_path)
        state.gold, state.search = GoldStore(tmp_path), SearchService(state.silver)
        state.pipeline = ProcessingPipeline(state.bronze, state.silver)
        yield test_client


def poll(client, task_id, seconds=120):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        info = client.get(f"/tasks/{task_id}").json()
        if info["finished_at"]:
            return info
        time.sleep(0.2)
    raise AssertionError("el trabajo no termino")


def test_analitica(client):
    state = app.state
    texts = ["<h1>A</h1><p>uno dos tres cuatro cinco</p>"] * 2 + ["<h1>B</h1><p>otro</p>"]
    ids = [state.bronze.save(scraped(f"https://s{i % 2}.example/", t)).id
           for i, t in enumerate(texts)]  # fmt: skip
    for document_id in ids[:2]:
        state.pipeline.process(document_id, CleaningRules())
    data = client.get("/analytics").json()
    assert (data["documents"], data["processed"], data["pending"]) == (3, 2, 1)
    assert (data["silver_documents"], data["duplicates"]) == (2, 1)
    assert {d["name"]: d["count"] for d in data["domains"]} == {"s0.example": 2, "s1.example": 1}
    assert data["mean_extraction_ms"] == 12 and data["extraction"] is None
    assert data["http_status"] == [{"name": "200", "count": 3}]


def test_lotes_en_segundo_plano(client):
    state = app.state
    document_id = state.bronze.save(scraped("https://a.example/", "<p>hola mundo</p>")).id
    body = {"document_ids": [str(document_id), str(uuid4())]}
    response = client.post("/process/batch?background=true", json=body)
    assert response.status_code == 202 and response.headers["location"].startswith("/tasks/")
    info = poll(client, response.json()["id"])
    assert info["status"] == "succeeded" and len(info["progress"]) == 2
    assert [i["error"] for i in info["result"]] == [None, "document_not_found"]
    assert client.get(f"/tasks/{uuid4()}").status_code == 404


def test_benchmark_sin_bloquear_el_servidor(client):
    config = {
        "sizes": [300],
        "engines": ["pandas", "polars_eager"],
        "operations": ["sort"],
        "repetitions": 2,
        "warmups": 0,
        "cold_processes": 1,
    }
    started = client.post("/benchmark", json=config)
    assert started.status_code == 202
    assert client.post("/benchmark", json=config).status_code == 409
    begin = time.perf_counter()
    assert client.get("/health").status_code == 200
    assert time.perf_counter() - begin < 1  # el bucle de eventos sigue libre
    info = poll(client, started.json()["id"])
    assert info["status"] == "succeeded", info["error"]
    listing = client.get("/benchmark/results").json()
    assert listing[0]["statuses"] == {"ok": 2}
    report = client.get(f"/benchmark/results/{listing[0]['id']}").json()
    assert {r["engine"] for r in report["results"]} == {"pandas", "polars_eager"}
    assert client.get(f"/benchmark/results/{uuid4()}").status_code == 404
    too_big = client.post("/benchmark", json={**config, "sizes": [5_000_000]})
    assert too_big.status_code == 422


def test_errores_uniformes(client):
    for path in ("/bronze/" + str(uuid4()), "/silver/" + str(uuid4()), "/gold/" + str(uuid4())):
        body = client.get(path).json()
        assert set(body) == {"error"} and body["error"]["code"] == "document_not_found"
