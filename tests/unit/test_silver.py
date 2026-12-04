from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.exceptions import CorruptDocumentError, DocumentNotFoundError, ProcessingError
from app.main import app
from app.medallion.bronze import BronzeStore
from app.medallion.pipeline import ProcessingPipeline
from app.medallion.silver import SilverStore
from app.parsers.html_parser import parse_html
from app.schemas.scraping import ScrapeResult
from app.schemas.silver import CleaningRules

WORDS = " ".join(f"palabra{i}" for i in range(400))
RULES = CleaningRules()


@pytest.fixture
def env(tmp_path):
    bronze, silver = BronzeStore(tmp_path), SilverStore(tmp_path)
    return bronze, silver, ProcessingPipeline(bronze, silver)


def add(bronze, body, url="https://a.example/?utm_source=x", raw=None):
    html = f"<html lang=es><head><title> Un  titulo </title></head><body>{body}</body></html>"
    result = ScrapeResult(
        url=url, final_url=url, status="success", http_status=200, content_type="text/html",
        raw_body=html.encode(), rendered_html=html, document=parse_html(html, url),
        started_at=datetime.now(UTC), duration_ms=1,
    )  # fmt: skip
    return bronze.save(result)


def test_trazabilidad_y_bronze_intacto(env):
    bronze, silver, pipeline = env
    record = add(bronze, f"<nav>menu</nav><h1>T</h1><p>{WORDS}</p>")
    raw = bronze.read_raw(record)
    doc = pipeline.process(record.id, RULES)
    assert silver.get(doc.id) == doc
    assert doc.bronze_document_id == record.id
    assert doc.bronze_content_hash == record.content_hash
    assert doc.title == "Un titulo" and doc.url == "https://a.example/"
    assert doc.description is None and doc.processing_rules == RULES
    assert "menu" not in doc.cleaned_text and WORDS in doc.cleaned_text
    assert bronze.read_raw(record) == raw
    after = bronze.get(record.id)
    assert after.processing_status == "processed"
    assert after.model_copy(update={"processing_status": "pending"}) == record


def test_duplicados_exactos_y_aproximados(env):
    bronze, _, pipeline = env
    original = pipeline.process(add(bronze, f"<p>{WORDS}</p>").id, RULES)
    exact = pipeline.process(add(bronze, f"<div><p>{WORDS}</p></div>").id, RULES)
    near = pipeline.process(add(bronze, f"<p>{WORDS} y algo mas al final</p>").id, RULES)
    other = pipeline.process(add(bronze, "<p>" + "otro texto distinto " * 50).id, RULES)
    assert original.duplicate_status == other.duplicate_status == "unique"
    assert (exact.duplicate_status, exact.duplicate_of) == ("exact_duplicate", original.id)
    assert (near.duplicate_status, near.duplicate_of) == ("near_duplicate", original.id)
    assert 0.85 <= near.similarity < 1


def test_reprocesar_no_duplica_contra_si_mismo(env):
    bronze, silver, pipeline = env
    record = add(bronze, f"<p>{WORDS}</p>")
    pipeline.process(record.id, RULES)
    pipeline.process(add(bronze, f"<p>{WORDS}</p>").id, RULES)
    again = pipeline.process(record.id, RULES)
    assert again.duplicate_status == "unique"
    assert silver.list(bronze_id=record.id).total == 2


def test_indice_se_reconstruye_al_reiniciar(env, tmp_path):
    bronze, _, pipeline = env
    first = pipeline.process(add(bronze, f"<p>{WORDS}</p>").id, RULES)
    fresh = ProcessingPipeline(bronze, SilverStore(tmp_path))
    second = fresh.process(add(bronze, f"<p>{WORDS}</p>").id, RULES)
    assert second.duplicate_of == first.id


def test_concurrencia_una_sola_copia_unica(env):
    bronze, _, pipeline = env
    ids = [add(bronze, f"<p>{WORDS}</p>").id for _ in range(12)]
    with ThreadPoolExecutor(12) as pool:
        docs = list(pool.map(lambda i: pipeline.process(i, RULES), ids))
    unique = [d for d in docs if d.duplicate_status == "unique"]
    assert len(unique) == 1
    assert {d.duplicate_of for d in docs} - {None} == {unique[0].id}


def test_sin_contenido(env):
    bronze, _, pipeline = env
    doc = pipeline.process(add(bronze, "").id, RULES)
    assert doc.duplicate_status == "not_compared" and doc.blocks == []
    assert "empty_text" in doc.validation_issues


def test_errores_marcan_el_documento(env, tmp_path, monkeypatch):
    bronze, _, pipeline = env
    with pytest.raises(DocumentNotFoundError):
        pipeline.process(uuid4(), RULES)
    record = add(bronze, "<p>x")
    path = tmp_path / "bronze" / record.rendered_content_path
    path.write_bytes(b"alterado")
    with pytest.raises(CorruptDocumentError):
        pipeline.process(record.id, RULES)
    assert bronze.get(record.id).processing_status == "failed"
    other = add(bronze, "<p>y")

    def fail(*args):
        raise RuntimeError("x")

    monkeypatch.setattr("app.medallion.pipeline.build_silver", fail)
    with pytest.raises(ProcessingError):
        pipeline.process(other.id, RULES)
    assert bronze.get(other.id).processing_status == "failed"


def test_api(env):
    bronze, silver, pipeline = env
    record = add(bronze, f"<nav>menu</nav><p>{WORDS}</p>")
    with TestClient(app) as client:
        app.state.bronze, app.state.silver, app.state.pipeline = bronze, silver, pipeline
        doc = client.post(f"/process/{record.id}").json()
        assert "menu" not in doc["cleaned_text"]
        rules = {"rules": {"remove_navigation": False, "extract_main_content": False}}
        assert "menu" in client.post(f"/process/{record.id}", json=rules).json()["cleaned_text"]
        assert client.get(f"/silver/{doc['id']}").json()["id"] == doc["id"]
        missing = str(uuid4())
        batch = client.post("/process/batch", json={"document_ids": [str(record.id), missing]})
        assert [i["error"] for i in batch.json()] == [None, "document_not_found"]
        assert client.get("/silver", params={"bronze_id": str(record.id)}).json()["total"] == 3
        bad = {"rules": {"inventada": 1}}
        assert client.post(f"/process/{record.id}", json=bad).status_code == 422
        assert client.get(f"/silver/{missing}").status_code == 404
