import hashlib
from datetime import UTC, datetime
from uuid import uuid4

import polars as pl
import pytest
from fastapi.testclient import TestClient

from app.core.exceptions import DocumentNotFoundError
from app.main import app
from app.medallion.bronze import BronzeStore
from app.medallion.gold import GoldStore
from app.medallion.pipeline import ProcessingPipeline
from app.medallion.silver import SilverStore
from app.parsers.html_parser import parse_html
from app.schemas.context import ContextRequest
from app.schemas.scraping import ScrapeResult
from app.schemas.silver import CleaningRules
from app.services.context import ContextService
from app.services.search import SearchService

FILLER = " ".join(f"relleno{i}" for i in range(80))
PAGES = {
    "https://a.example/indices": f"""<h1>Índices</h1><p>Introducción. {FILLER}</p><h2>B-Tree</h2>
        <p>Los índices B-Tree ordenan claves y admiten rangos.</p><h2>Hash</h2><p>Igualdad.</p>""",
    "https://b.example/vacuum": f"<h1>Vacuum</h1><p>Recupera espacio en disco. {FILLER}</p>",
}


@pytest.fixture
def env(tmp_path):
    bronze, silver, gold = BronzeStore(tmp_path), SilverStore(tmp_path), GoldStore(tmp_path)
    pipeline = ProcessingPipeline(bronze, silver)
    for url, body in [*PAGES.items(), ("https://a.example/indices", PAGES[next(iter(PAGES))])]:
        html = f"<html lang=es><head><title>T</title></head><body>{body}</body></html>"
        result = ScrapeResult(
            url=url, final_url=url, status="success", http_status=200,
            content_type="text/html", raw_body=html.encode(), rendered_html=html,
            document=parse_html(html, url), started_at=datetime.now(UTC), duration_ms=1,
        )  # fmt: skip
        pipeline.process(bronze.save(result).id, CleaningRules())
    search = SearchService(silver)
    return bronze, silver, gold, search, ContextService(search, bronze)


def make_result(env, query="índices B-Tree"):
    _, _, gold, _, service = env
    request = ContextRequest(query=query, budget_tokens=60, chunk_tokens=30)
    response = service.build(request)
    return gold.save_result(request, response, response.considered), response


def test_trazabilidad_gold_silver_bronze(env):
    bronze, silver, gold, _, _ = env
    record, response = make_result(env)
    assert gold.get_result(record.id) == record
    assert record.context == response.context and record.references
    for reference in record.references:
        document = silver.get(reference.silver_id)
        assert document.bronze_document_id == reference.bronze_id
        original = bronze.get(reference.bronze_id)
        assert hashlib.sha256(bronze.read_raw(original)).hexdigest() == original.content_hash
        assert document.bronze_content_hash == original.content_hash
        for position in reference.block_positions:
            assert document.blocks[position].text in record.context
    assert 0 < record.relevance_score <= 1
    assert set(record.silver_ids) == set(response.considered)


def test_listado_y_errores(env):
    gold = env[2]
    first, _ = make_result(env)
    second, _ = make_result(env, "vacuum")
    page = gold.list_results()
    assert page.total == 2 and page.items[0].id == second.id
    assert page.items[1].selected_tokens == first.tokens.selected
    with pytest.raises(DocumentNotFoundError):
        gold.get_result(uuid4())


def test_reporte_con_tablas_parquet(env):
    _, _, gold, search, _ = env
    assert gold.latest_report() is None
    documents = search.scope(None, include_duplicates=True)
    report = gold.build_report(documents)
    assert report.documents == 3 and report.duplicates == 1 and report.unique_documents == 2
    assert {d.domain for d in report.domains} == {"a.example", "b.example"}
    a = next(d for d in report.domains if d.domain == "a.example")
    assert a.documents == 2 and a.duplicates == 1
    assert report.block_kinds["heading"] == 7
    docs = pl.read_parquet(gold.root / report.files["documents"])
    blocks = pl.read_parquet(gold.root / report.files["blocks"])
    assert docs.height == 3 and blocks.height == report.chunks
    assert set(blocks["silver_id"]) == set(docs["silver_id"])
    assert report.quality["count"] == 3
    assert gold.latest_report() == report


def test_api(env):
    bronze, silver, gold, search, service = env
    with TestClient(app) as client:
        s = app.state
        s.bronze, s.silver, s.gold, s.search, s.context = bronze, silver, gold, search, service
        response = client.post("/optimize-context", json={"query": "hash", "budget_tokens": 60})
        gold_id = response.json()["gold_id"]
        assert client.get(f"/gold/{gold_id}").json()["context"] == response.json()["context"]
        assert client.get("/gold").json()["total"] == 1
        skipped = client.post(
            "/optimize-context", json={"query": "hash", "budget_tokens": 60, "store": False}
        )
        assert skipped.json()["gold_id"] is None and client.get("/gold").json()["total"] == 1
        assert client.get("/gold/report").status_code == 404
        built = client.post("/gold/report").json()
        assert client.get("/gold/report").json()["id"] == built["id"]
        assert client.get(f"/gold/{uuid4()}").status_code == 404
