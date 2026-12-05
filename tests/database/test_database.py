"""PostgreSQL real. Cada ejecucion crea su propia base y la borra: nunca usa una existente.

$env:TEST_DATABASE_URL = "postgresql+psycopg://usuario:clave@localhost:5432/postgres"
pytest -m database
"""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, make_url, select, text
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import DatabaseError, DocumentNotFoundError
from app.database.catalog import Catalog
from app.database.connection import PROJECT, Database
from app.database.models import (
    BenchmarkRun,
    BronzeDocumentRow,
    Dataset,
    DatasetRecord,
    DocumentChunk,
    ScrapingJob,
    SilverDocumentRow,
    Source,
)
from app.main import app
from app.medallion.bronze import BronzeStore
from app.medallion.pipeline import ProcessingPipeline, store_bronze
from app.medallion.silver import SilverStore
from app.parsers.html_parser import parse_html
from app.schemas.benchmark import BenchmarkReport
from app.schemas.scraping import ErrorInfo, ScrapeResult
from app.schemas.silver import CleaningRules

pytestmark = pytest.mark.database
WORDS = " ".join(f"palabra{i}" for i in range(300))
RULES = CleaningRules()


def alembic_config(url):
    config = Config(str(PROJECT / "alembic.ini"))
    config.attributes["url"] = url
    return config


@pytest.fixture(scope="module")
def database_url():
    server = os.environ.get("TEST_DATABASE_URL")
    if not server:
        pytest.skip("TEST_DATABASE_URL no definida")
    name = f"wde_test_{uuid4().hex[:12]}"
    admin = create_engine(server, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(server).set(database=name).render_as_string(hide_password=False)
    try:
        command.upgrade(alembic_config(url), "head")
        yield url
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture
def database(database_url):
    value = Database(database_url)
    with value.session() as session:
        tables = ", ".join(
            session.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                                 "AND tablename <> 'alembic_version'"))
        )  # fmt: skip
        session.execute(text(f"TRUNCATE {tables} CASCADE"))
    yield value
    value.close()


@pytest.fixture
def env(database, tmp_path):
    catalog = Catalog(database)
    bronze, silver = BronzeStore(tmp_path), SilverStore(tmp_path)
    return catalog, bronze, silver, ProcessingPipeline(bronze, silver, catalog)


def count(database, model):
    with database.session() as session:
        return session.scalar(select(func.count()).select_from(model))


def scraped(body=f"<h1>T</h1><p>{WORDS}</p>", url="https://a.example/x"):
    html = f"<html lang=es><head><title>t</title></head><body>{body}</body></html>"
    return ScrapeResult(
        url=url, final_url=url, status="success", http_status=200, content_type="text/html",
        raw_body=html.encode(), rendered_html=html, document=parse_html(html, url),
        started_at=datetime.now(UTC), duration_ms=10, attempts=1,
    )  # fmt: skip


def failed(url="https://a.example/x"):
    return ScrapeResult(
        url=url, status="failed", started_at=datetime.now(UTC), duration_ms=5, attempts=3,
        error=ErrorInfo(code="timeout", message="lento"),
    )  # fmt: skip


def test_migraciones_coinciden_con_los_modelos_y_son_reversibles(database_url, database):
    config = alembic_config(database_url)
    command.check(config)
    command.downgrade(config, "base")
    assert database.revision()[0] is None
    assert Catalog(database).health()["status"] == "migration_required"
    with pytest.raises(DatabaseError):
        Catalog(database).sync(None, None)
    command.upgrade(config, "head")
    assert Catalog(database).health()["status"] == "ok"


def test_indices_gin_y_btree(database):
    with database.session() as session:
        kinds = set(session.scalars(text(
            "SELECT am.amname FROM pg_class c JOIN pg_am am ON am.oid = c.relam "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.relkind = 'i' AND n.nspname = 'public'"
        )))  # fmt: skip
    assert {"btree", "gin"} <= kinds


async def test_extraccion_crea_origen_trabajo_y_documento(env, database):
    catalog, bronze, *_ = env
    result = await store_bronze(bronze, scraped(), catalog)
    job = catalog.job(result.job_id)
    assert job.bronze_ids == [result.bronze_id] and job.domain == "a.example"
    assert job.completed_at > job.started_at
    page = catalog.list_bronze(10, 0)
    assert page.total == 1 and page.items[0].id == result.bronze_id
    assert page == bronze.list(10, 0)


async def test_extracciones_fallidas_tambien_se_registran(env, database):
    catalog, bronze, *_ = env
    result = await store_bronze(bronze, failed(), catalog)
    job = catalog.job(result.job_id)
    assert (job.status, job.error_code, job.bronze_ids) == ("failed", "timeout", [])
    invalid = await store_bronze(bronze, failed("no-es-url"), catalog)
    assert catalog.job(invalid.job_id).domain is None
    assert count(database, Source) == 1
    with pytest.raises(DocumentNotFoundError):
        catalog.job(uuid4())


async def test_silver_bloques_y_duplicados(env, database):
    catalog, bronze, silver, pipeline = env
    first = pipeline.process((await store_bronze(bronze, scraped(), catalog)).bronze_id, RULES)
    copy = pipeline.process((await store_bronze(bronze, scraped(), catalog)).bronze_id, RULES)
    assert first.storage_warnings == copy.storage_warnings == []
    with database.session() as session:
        row = session.get(SilverDocumentRow, copy.id)
        assert row.duplicate_of == first.id and row.cleaned_text == copy.cleaned_text
        assert [c.content for c in row.chunks] == [b.text for b in copy.blocks]
        assert all(c.token_count is None for c in row.chunks)
        found = session.scalars(
            select(DocumentChunk).where(DocumentChunk.meta.contains({"kind": "heading"}))
        ).all()
        assert len(found) == 2
        assert session.get(BronzeDocumentRow, copy.bronze_document_id).processing_status == (
            "processed"
        )
    assert catalog.list_silver(10, 0, None) == silver.list(10, 0)
    assert catalog.list_silver(10, 0, first.bronze_document_id).total == 1


async def test_fallo_de_procesamiento_actualiza_el_estado(env, database, tmp_path):
    catalog, bronze, _, pipeline = env
    result = await store_bronze(bronze, scraped(), catalog)
    record = bronze.get(result.bronze_id)
    (tmp_path / "bronze" / record.rendered_content_path).write_bytes(b"x")
    with pytest.raises(Exception, match="SHA-256"):
        pipeline.process(result.bronze_id, RULES)
    assert catalog.list_bronze(1, 0).items[0].processing_status == "failed"


async def test_caracteres_que_postgres_rechaza(env, database):
    catalog, bronze, *_ = env
    result = scraped()
    result.document.title = "a\x00b"
    result.document.metadata = {"k\x00": ["v\x00"]}
    saved = await store_bronze(bronze, result, catalog)
    assert "database_error" not in saved.warnings
    assert catalog.list_bronze(1, 0).items[0].title == "a\ufffdb"


async def test_url_larga(env):
    catalog, bronze, *_ = env
    url = "https://a.example/" + "".join(chr(97 + i % 26) for i in range(8000))
    result = scraped()
    result.final_url = url
    assert (await store_bronze(bronze, result, catalog)).warnings == ["database_error"]
    result = scraped()
    result.final_url = url[:2048]
    assert (await store_bronze(bronze, result, catalog)).warnings == []


async def test_sincronizar_reconstruye_e_es_idempotente(env, database, tmp_path):
    catalog, bronze, silver, _ = env
    offline = ProcessingPipeline(bronze, silver)  # sin base de datos
    for _ in range(2):
        offline.process((await store_bronze(bronze, scraped())).bronze_id, RULES)
    assert count(database, BronzeDocumentRow) == 0
    folder = tmp_path / "bench"
    folder.mkdir()
    sample = (PROJECT / "docs/benchmarks/2026-12-03.json").read_text(encoding="utf-8")
    (folder / "a.json").write_text(sample, encoding="utf-8")
    for _ in range(2):
        report = catalog.sync(bronze, silver, folder)
        assert (report.bronze, report.silver, report.benchmarks) == (2, 2, 1)
        assert report.errors == []
    assert count(database, BronzeDocumentRow) == count(database, SilverDocumentRow) == 2
    expected = len(BenchmarkReport.model_validate_json(sample).results)
    assert count(database, BenchmarkRun) == expected
    with database.session() as session:
        skipped = session.scalars(select(BenchmarkRun).filter_by(status="skipped")).first()
        assert skipped.execution_time_ms is None


async def test_sincronizar_conserva_el_trabajo_y_los_bloques(env, database):
    catalog, bronze, silver, pipeline = env
    result = await store_bronze(bronze, scraped(), catalog)
    pipeline.process(result.bronze_id, RULES)

    def chunk_ids():
        with database.session() as session:
            return set(session.scalars(select(DocumentChunk.id)))

    before = chunk_ids()
    catalog.sync(bronze, silver)
    assert chunk_ids() == before
    assert catalog.job(result.job_id).bronze_ids == [result.bronze_id]


async def test_sincronizar_informa_de_registros_danados(env, tmp_path):
    catalog, bronze, silver, pipeline = env
    good = await store_bronze(bronze, scraped())
    bad = await store_bronze(bronze, scraped())
    (tmp_path / "bronze" / "documents" / f"{bad.bronze_id}.json").write_text("{")
    report = catalog.sync(bronze, silver)
    assert report.bronze == 1 and report.errors == [f"bronze {bad.bronze_id}: corrupt_document"]
    assert catalog.list_bronze(10, 0).items[0].id == good.bronze_id


async def test_concurrencia_crea_un_solo_origen(env, database):
    catalog, *_ = env
    with ThreadPoolExecutor(10) as pool:
        list(pool.map(lambda _: catalog.record_scrape(failed(), None), range(40)))
    assert count(database, Source) == 1 and count(database, ScrapingJob) == 40


def test_transaccion_se_revierte(database):
    with pytest.raises(RuntimeError), database.session() as session:
        session.add(Source(domain="x", base_url="https://x"))
        session.flush()
        raise RuntimeError
    assert count(database, Source) == 0


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO scraping_jobs (id,url,status,attempts,started_at,completed_at) "
        "VALUES (gen_random_uuid(),'u','raro',1,now(),now())",
        "INSERT INTO scraping_jobs (id,url,status,attempts,started_at,completed_at) "
        "VALUES (gen_random_uuid(),'u','failed',1,now(),now() - interval '1 day')",
        "INSERT INTO sources (id,domain,base_url) VALUES (gen_random_uuid(),NULL,'u')",
        "INSERT INTO datasets (id,name,version,format,record_count,file_path) "
        "VALUES (gen_random_uuid(),'n','1','exe',0,'p')",
        "INSERT INTO dataset_records (id,dataset_id,content) "
        "VALUES (gen_random_uuid(),gen_random_uuid(),'{}')",
        "INSERT INTO benchmark_runs (id,report_id,engine,operation,dataset_size,status,metadata,"
        "created_at) VALUES (gen_random_uuid(),gen_random_uuid(),'e','o',0,'ok','{}',now())",
    ],
)
def test_restricciones(database, sql):
    with pytest.raises(IntegrityError), database.engine.begin() as connection:
        connection.execute(text(sql))


async def test_borrado_protegido_por_datasets(env, database):
    catalog, bronze, _, pipeline = env
    result = await store_bronze(bronze, scraped(), catalog)
    doc = pipeline.process(result.bronze_id, RULES)
    delete = text("DELETE FROM bronze_documents")
    with database.session() as session:
        dataset = Dataset(name="d", version="1", format="jsonl", record_count=1, file_path="p")
        session.add(dataset)
        session.flush()
        session.add(
            DatasetRecord(dataset_id=dataset.id, source_document_id=doc.id, content={"a": 1})
        )
    with pytest.raises(IntegrityError), database.engine.begin() as connection:
        connection.execute(delete)
    with database.engine.begin() as connection:
        connection.execute(text("DELETE FROM datasets"))
        connection.execute(delete)
    assert count(database, SilverDocumentRow) == count(database, DocumentChunk) == 0
    assert count(database, ScrapingJob) == 1  # el historial de trabajos se conserva


async def test_postgres_caido_no_pierde_trabajo(env, database_url, tmp_path):
    _, bronze, silver, _ = env
    down = make_url(database_url).set(port=1).render_as_string(hide_password=False)
    catalog = Catalog(Database(down))
    result = await store_bronze(bronze, scraped(), catalog)
    assert result.status == "success" and result.bronze_id and result.job_id is None
    assert result.warnings == ["database_error"]
    doc = ProcessingPipeline(bronze, silver, catalog).process(result.bronze_id, RULES)
    assert doc.storage_warnings == ["database_error"] and silver.get(doc.id).id == doc.id
    with TestClient(app) as client:
        app.state.catalog = catalog
        assert client.get("/health/database").status_code == 503
        response = client.get("/bronze")
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "database_error"


async def test_api(env, database):
    catalog, bronze, silver, pipeline = env
    result = await store_bronze(bronze, scraped(), catalog)
    with TestClient(app) as client:
        app.state.bronze, app.state.silver = bronze, silver
        app.state.catalog, app.state.pipeline = catalog, pipeline
        assert client.get("/health/database").json()["status"] == "ok"
        assert client.get("/bronze").json()["total"] == 1
        assert client.get(f"/jobs/{result.job_id}").json()["status"] == "success"
        assert client.get(f"/jobs/{uuid4()}").status_code == 404
        client.post(f"/process/{result.bronze_id}")
        assert client.get("/silver").json()["total"] == 1
        # Las peticiones rechazadas tambien dejan rastro.
        rejected = client.post("/scrape", json={"url": "http://10.0.0.1/"}).json()
        assert client.get(f"/jobs/{rejected['job_id']}").json()["error_code"] == (
            "unsafe_destination"
        )


async def test_gold_con_varias_fuentes(env, database, tmp_path):
    from app.database.models import GoldResult as GoldRow
    from app.database.models import GoldResultSource
    from app.medallion.gold import GoldStore
    from app.schemas.context import ContextRequest
    from app.services.context import ContextService
    from app.services.search import SearchService

    catalog, bronze, silver, pipeline = env
    for url in ("https://a.example/x", "https://b.example/y"):
        result = await store_bronze(bronze, scraped(url=url, body=f"<h1>T</h1><p>{WORDS} {url}"))
        pipeline.process(result.bronze_id, RULES)
    service = ContextService(SearchService(silver), bronze)
    request = ContextRequest(query="palabra1 example", budget_tokens=400, include_duplicates=True)
    response = service.build(request)
    record = GoldStore(tmp_path).save_result(request, response, response.considered)
    for _ in range(2):  # idempotente
        catalog.record_gold(record)
    with database.session() as session:
        row = session.get(GoldRow, record.id)
        assert row.optimized_tokens == record.tokens.selected
        assert len(row.sources) == len(record.references) >= 2
        assert {s.silver_document_id for s in row.sources} == {
            r.silver_id for r in record.references
        }
    with database.engine.begin() as connection:
        connection.execute(text("DELETE FROM silver_documents"))
    assert count(database, GoldResultSource) == count(database, GoldRow) == 0


async def test_datasets_registrados_y_protegen_sus_fuentes(env, database, tmp_path):
    from app.database.models import Dataset as DatasetRow
    from app.datasets.exporter import DatasetStore
    from app.schemas.datasets import DocumentDatasetRequest
    from app.services.datasets import DatasetService
    from app.services.search import SearchService

    catalog, bronze, silver, pipeline = env
    result = await store_bronze(bronze, scraped(), catalog)
    pipeline.process(result.bronze_id, RULES)
    store = DatasetStore(tmp_path)
    service = DatasetService(store, SearchService(silver), catalog)
    rights = {"license": "CC0", "confirmed": True}
    manifest = service.create(DocumentDatasetRequest(name="d", rights=rights))
    assert manifest.storage_warnings == []
    assert count(database, DatasetRecord) == sum(manifest.counts.values()) > 0
    with database.session() as session:
        assert session.get(DatasetRow, manifest.id).file_path == "datasets/d/v1"
    report = catalog.sync(bronze, silver, dataset_store=store)
    assert report.datasets == 1 and report.errors == []
    assert count(database, DatasetRecord) == sum(manifest.counts.values())
    with pytest.raises(IntegrityError), database.engine.begin() as connection:
        connection.execute(text("DELETE FROM silver_documents"))
