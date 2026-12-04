from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.medallion.bronze import BronzeStore
from app.medallion.gold import GoldStore
from app.medallion.pipeline import ProcessingPipeline
from app.medallion.silver import SilverStore
from app.parsers.html_parser import parse_html
from app.schemas.scraping import ScrapeResult
from app.schemas.silver import CleaningRules
from app.services.context import ContextService
from app.services.search import SearchService
from app.web.routes import chart, spanish_number

EVIL = "<script>alert('x')</script>"
HEADERS = {"X-Requested-With": "web-data-engine"}


@pytest.fixture
def client(tmp_path):
    with TestClient(app) as test_client:
        s = app.state
        s.settings = Settings(_env_file=None, data_directory=tmp_path)
        s.bronze, s.silver, s.gold = (
            BronzeStore(tmp_path),
            SilverStore(tmp_path),
            GoldStore(tmp_path),
        )
        s.search = SearchService(s.silver)
        s.context = ContextService(s.search, s.bronze)
        s.pipeline = ProcessingPipeline(s.bronze, s.silver)
        yield test_client


def add(processed=True):
    url = "https://mal.example/x"
    html = (f"<html><head><title>{EVIL}</title></head><body><h1>{EVIL}</h1>"
            f"<p>texto del indice btree con {EVIL} incrustado</p></body></html>")  # fmt: skip
    result = ScrapeResult(
        url=url, final_url=url, status="success", http_status=200, content_type="text/html",
        raw_body=html.encode(), rendered_html=html, document=parse_html(html, url),
        started_at=datetime.now(UTC), duration_ms=5,
    )  # fmt: skip
    record = app.state.bronze.save(result)
    if processed:
        app.state.pipeline.process(record.id, CleaningRules())
    return record


@pytest.mark.parametrize("path", ["/ui", "/ui/medallion", "/ui/context", "/ui/analytics",
                                  "/ui/benchmark"])  # fmt: skip
def test_paginas_vacias_orientan_al_usuario(client, path):
    response = client.get(path)
    assert response.status_code == 200 and "<title>" in response.text
    assert "Content-Security-Policy" in response.headers


def test_raiz_redirige(client):
    assert client.get("/", follow_redirects=False).headers["location"] == "/ui"


@pytest.mark.parametrize("path", ["/ui", "/ui/medallion", "/ui/context", "/ui/analytics"])
def test_contenido_ajeno_no_se_ejecuta(client, path):
    add()
    text = client.get(path).text
    assert EVIL not in text and "&lt;script&gt;" in text or path == "/ui/analytics"
    assert "<script>alert" not in text


def test_contexto_desde_el_panel(client):
    add()
    response = client.post("/ui/context", data={"query": "indice btree", "budget_tokens": 200},
                           headers=HEADERS)  # fmt: skip
    assert response.status_code == 200 and "Reducción" in response.text
    assert "<script>alert" not in response.text and app.state.gold.list_results().total == 1


def test_acciones_exigen_origen_del_panel(client):
    record = add(processed=False)
    assert client.post(f"/ui/process/{record.id}").status_code == 403
    foreign = {**HEADERS, "Origin": "https://evil.example"}
    assert client.post(f"/ui/process/{record.id}", headers=foreign).status_code == 403
    ok = client.post(f"/ui/process/{record.id}", headers=HEADERS, follow_redirects=False)
    assert ok.status_code == 303 and ok.headers["hx-redirect"].endswith(str(record.id))
    assert client.post("/ui/scrape", data={"urls": "http://a"}).status_code == 403


def test_validacion_de_formularios(client):
    response = client.post("/ui/scrape", data={"urls": "\n".join(["x"] * 51)}, headers=HEADERS)
    assert "entre 1 y 50" in response.text
    response = client.post("/ui/benchmark", data={"size": 5_000_000}, headers=HEADERS)
    assert "Elige" in response.text


def test_medallion_muestra_las_tres_capas(client):
    record = add()
    text = client.get(f"/ui/medallion?id={record.id}").text
    for label in ("HTML original", "Texto visible", "Silver", "Bronze", "Gold"):
        assert label in text


def test_datos_de_graficos_no_cierran_la_etiqueta():
    text = chart("bar", ["</script><b>"], [{"data": [1]}])
    assert "</script>" not in text and "<" not in text and "\\u003c" in text


def test_formato_numerico():
    assert spanish_number(1234567.891, 2) == "1.234.567,89"
    assert spanish_number(5) == "5" and spanish_number(None) == "—"


def test_sin_javascript_en_linea():
    """La politica CSP lo bloquearia: todo el comportamiento va en /static/dashboard.js."""
    import re
    from pathlib import Path

    for path in Path("app/templates").rglob("*.html"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\son[a-z]+\s*=", text), path
        assert not re.search(r"<script(?![^>]*(src=|application/json))", text), path
