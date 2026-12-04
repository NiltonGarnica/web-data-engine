import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.exceptions import CorruptDocumentError, DocumentNotFoundError, StorageError
from app.main import app
from app.medallion.bronze import BronzeStore
from app.medallion.pipeline import store_bronze
from app.parsers.html_parser import parse_html
from app.schemas.scraping import ErrorInfo, ScrapeResult

RAW = '<title>Año</title><a href="/x">x</a><p>hola'.encode("latin-1")
RENDERED = "<html><head><title>Año</title></head><body><p>renderizado</p></body></html>"


def make(raw=RAW, rendered=RENDERED, url="https://a.example/"):
    return ScrapeResult(
        url=url, final_url=url, status="success", http_status=200, content_type="text/html",
        raw_body=raw, rendered_html=rendered,
        response_headers={"content-type": "text/html; charset=latin-1", "set-cookie": "s=1"},
        document=parse_html(raw.decode("latin-1"), url),
        started_at=datetime.now(UTC), duration_ms=12.5, attempts=1,
    )  # fmt: skip


@pytest.fixture
def store(tmp_path):
    return BronzeStore(tmp_path)


def files(tmp_path):
    return [p for p in (tmp_path / "bronze").rglob("*") if p.is_file()]


def test_conserva_bytes_exactos_y_metadatos(store):
    saved = store.save(make())
    record = store.get(saved.id)
    assert record == saved
    assert store.read_raw(record) == RAW
    assert store.read_rendered(record) == RENDERED.encode()
    assert record.content_hash == hashlib.sha256(RAW).hexdigest()
    assert record.size_bytes == len(RAW)
    assert record.title == "Año" and record.links[0].url == "https://a.example/x"
    assert record.processing_status == "pending"
    assert "set-cookie" not in record.response_headers


def test_mismo_contenido_se_guarda_una_vez(store, tmp_path):
    first, second = store.save(make()), store.save(make())
    assert first.id != second.id and first.content_hash == second.content_hash
    assert len([p for p in files(tmp_path) if p.suffix == ".bin"]) == 2  # raw y rendered
    assert store.list().total == 2


def test_guardado_concurrente(store, tmp_path):
    with ThreadPoolExecutor(16) as pool:
        records = list(pool.map(lambda _: store.save(make()), range(64)))
    assert len({r.id for r in records}) == 64
    assert store.read_raw(records[-1]) == RAW
    assert not [p for p in files(tmp_path) if p.suffix == ".tmp"]


def test_documento_inexistente(store):
    with pytest.raises(DocumentNotFoundError):
        store.get(uuid4())


def test_detecta_contenido_alterado_y_lo_repara_al_reextraer(store, tmp_path):
    record = store.save(make())
    (tmp_path / "bronze" / record.raw_content_path).write_bytes(b"alterado")
    with pytest.raises(CorruptDocumentError):
        store.read_raw(record)
    store.save(make())
    assert store.read_raw(record) == RAW


def test_detecta_contenido_ausente(store, tmp_path):
    record = store.save(make())
    (tmp_path / "bronze" / record.raw_content_path).unlink()
    with pytest.raises(CorruptDocumentError):
        store.read_raw(record)


def test_detecta_registro_danado(store, tmp_path):
    record = store.save(make())
    (tmp_path / "bronze" / "documents" / f"{record.id}.json").write_text("{")
    with pytest.raises(CorruptDocumentError):
        store.get(record.id)


def test_ruta_manipulada_no_escapa(store, tmp_path):
    (tmp_path / "secreto").write_text("x")
    record = store.save(make()).model_copy(update={"raw_content_path": "../secreto"})
    assert store.read_raw(record) == RAW


def test_fallo_de_escritura_no_deja_registro(store, tmp_path, monkeypatch):
    def fail(*args):
        raise OSError("disco lleno")

    monkeypatch.setattr("app.medallion.storage.os.replace", fail)
    with pytest.raises(StorageError):
        store.save(make())
    assert files(tmp_path) == []


async def test_fallo_de_disco_conserva_la_extraccion(store, monkeypatch):
    def fail(*args):
        raise StorageError("x")

    monkeypatch.setattr(store, "save", fail)
    result = await store_bronze(store, make())
    assert result.status == "success" and result.bronze_id is None
    assert "storage_error" in result.warnings


async def test_fallidas_no_se_guardan(store, tmp_path):
    failed = ScrapeResult(
        url="x", status="failed", started_at=datetime.now(UTC), duration_ms=0,
        error=ErrorInfo(code="timeout", message=""),
    )  # fmt: skip
    assert (await store_bronze(store, failed)).bronze_id is None
    assert files(tmp_path) == []


def test_lista_paginada_reciente_primero(store):
    ids = [store.save(make(url=f"https://a.example/{i}")).id for i in range(3)]
    page = store.list(limit=2)
    assert page.total == 3 and [i.id for i in page.items][0] in ids and len(page.items) == 2
    assert page.items[0].created_at >= page.items[1].created_at


def test_api(store):
    rendered = store.save(make())
    static = store.save(make(rendered=None))
    with TestClient(app) as client:
        app.state.bronze = store
        assert client.get("/bronze").json()["total"] == 2
        assert client.get(f"/bronze/{rendered.id}").json()["content_hash"] == rendered.content_hash
        response = client.get(f"/bronze/{rendered.id}/content")
        assert response.content == RAW
        assert response.headers["content-disposition"].startswith("attachment")
        assert client.get(f"/bronze/{static.id}/content?variant=rendered").status_code == 404
        assert client.get(f"/documents/{rendered.id}").json()["text"] == "renderizado"
        assert client.get(f"/documents/{static.id}").json()["title"] == "Año"
        missing = client.get(f"/bronze/{uuid4()}")
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "document_not_found"
        assert client.get("/bronze/..%2Fsecreto").status_code in (404, 422)


def test_respuesta_json_no_expone_bytes():
    data = make().model_dump(mode="json")
    assert "raw_body" not in data and "response_headers" not in data
