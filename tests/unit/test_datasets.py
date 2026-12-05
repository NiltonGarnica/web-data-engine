import csv
import json
from datetime import UTC, datetime

import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.exceptions import EngineOperationError
from app.datasets.builder import build_example_records
from app.datasets.dataset_validator import fingerprint
from app.datasets.exporter import DatasetStore
from app.datasets.splitter import assign, merge_near_duplicates
from app.main import app
from app.medallion.bronze import BronzeStore
from app.medallion.pipeline import ProcessingPipeline
from app.medallion.silver import SilverStore
from app.parsers.html_parser import parse_html
from app.schemas.datasets import (
    ConversationExample,
    DocumentDatasetRequest,
    ExampleDatasetRequest,
    Rights,
    SplitRatios,
)
from app.schemas.scraping import ScrapeResult
from app.schemas.silver import CleaningRules
from app.services.datasets import DatasetService
from app.services.search import SearchService

RIGHTS = {"license": "CC-BY-4.0", "confirmed": True}


def scraped(url, body):
    html = f"<html lang=es><head><title>T</title></head><body>{body}</body></html>"
    return ScrapeResult(
        url=url, final_url=url, status="success", http_status=200, content_type="text/html",
        raw_body=html.encode(), rendered_html=html, document=parse_html(html, url),
        started_at=datetime.now(UTC), duration_ms=1,
    )  # fmt: skip


def page_body(i: int) -> str:
    """Vocabulario propio por pagina: si no, todas serian casi duplicados entre si."""
    first = " ".join(f"p{i}palabra{j}" for j in range(60))
    second = " ".join(f"p{i}otra{j}" for j in range(60))
    return f"<h1>Página {i}</h1><p>{first}</p><h2>Otra</h2><p>{second}</p>"


@pytest.fixture
def service(tmp_path):
    bronze, silver = BronzeStore(tmp_path), SilverStore(tmp_path)
    pipeline = ProcessingPipeline(bronze, silver)
    for i in range(12):
        body = page_body(i)
        pipeline.process(bronze.save(scraped(f"https://s{i % 3}.example/p{i}", body)).id,
                         CleaningRules())  # fmt: skip
    # copia exacta de la pagina 0 (duplicado en Silver)
    copy = bronze.save(scraped("https://s0.example/copia", page_body(0)))
    pipeline.process(copy.id, CleaningRules())
    return DatasetService(DatasetStore(tmp_path), SearchService(silver), None)


def request(**extra):
    return DocumentDatasetRequest(name="docs", rights=RIGHTS, **extra)


def test_derechos_obligatorios():
    with pytest.raises(ValidationError):
        Rights(license="CC-BY-4.0", confirmed=False)
    with pytest.raises(ValidationError):
        DocumentDatasetRequest(name="../x", rights=RIGHTS)
    with pytest.raises(ValidationError):
        SplitRatios(train=0.9, validation=0.2, test=0)


def test_dataset_documental_trazable_y_sin_contaminacion(service):
    manifest = service.create(request(unit="chunk", chunk_tokens=200))
    records = service.store.records(manifest.id)
    assert manifest.version == 1 and sum(manifest.counts.values()) == len(records) > 0
    assert manifest.rejected and "duplicado" in manifest.rejected[0].reason
    for record in records:
        assert set(record.content) >= {"text", "source", "quality_score"}
        standard = {k: record.content[k] for k in ("text", "source", "quality_score")}
        assert record.silver_id and record.bronze_id and record.id == fingerprint(standard)
    by_group = {}
    for record in records:
        by_group.setdefault(record.group, set()).add(record.split)
    assert all(len(splits) == 1 for splits in by_group.values())
    assert len({r.split for r in records}) > 1
    assert len(manifest.sources) == 12


def test_versiones_inmutables_y_reproducibles(service):
    first = service.create(request())
    second = service.create(request())
    assert (first.version, second.version) == (1, 2)
    assert first.content_hash == second.content_hash
    assert [r.split for r in service.store.records(first.id)] == [
        r.split for r in service.store.records(second.id)
    ]
    other_seed = service.create(request(seed=99))
    assert other_seed.content_hash == first.content_hash


def test_filtros(service):
    assert service.preview(request(filters={"min_quality": 1.01 - 0.01, "min_words": 0}))
    strict = service.preview(request(filters={"min_words": 10_000}))
    assert strict["records"] == 0
    loose = service.preview(request(filters={"include_duplicates": True}))
    normal = service.preview(request())
    assert loose["records"] == normal["records"]  # la copia exacta se elimina igualmente
    assert loose["duplicates_removed"] > normal["duplicates_removed"]


def test_casi_duplicados_quedan_juntos():
    base = " ".join(f"palabra{i}" for i in range(200))
    texts = [base, base + " extra", " ".join(f"otra{i}" for i in range(200))]
    groups, merged = merge_near_duplicates(texts, ["a", "b", "c"])
    assert groups[0] == groups[1] != groups[2] and merged == 1
    assert assign("g", SplitRatios(), 1) == assign("g", SplitRatios(), 1)
    only_train = SplitRatios(train=1, validation=0, test=0)
    assert {assign(str(i), only_train, 1) for i in range(50)} == {"train"}


def test_ejemplos_validados():
    examples = [
        {"instruction": "Explica B-Tree", "output": "Un árbol equilibrado."},
        {"instruction": "  explica  b-tree", "output": "un árbol equilibrado."},  # repetido
        {"instruction": "", "output": "x"},
        {"instruction": "a", "output": "b", "extra": 1},
    ]
    body = ExampleDatasetRequest(kind="instruction", name="ins", examples=examples,
                                 verified=True, rights=RIGHTS)  # fmt: skip
    records, rejected, duplicates, _ = build_example_records(body)
    assert len(records) == 1 and duplicates == 1 and [r.index for r in rejected] == [2, 3]
    with pytest.raises(ValidationError):
        ExampleDatasetRequest(kind="instruction", name="x", examples=examples, verified=False,
                              rights=RIGHTS)  # fmt: skip


@pytest.mark.parametrize(
    "messages,valid",
    [([("user", "hola"), ("assistant", "hola")], True),
     ([("system", "s"), ("user", "u"), ("assistant", "a")], True),
     ([("user", "u")], False), ([("user", "u"), ("user", "u2")], False),
     ([("assistant", "a"), ("user", "u")], False),
     ([("user", "u"), ("system", "s"), ("assistant", "a")], False)],
)  # fmt: skip
def test_conversaciones(messages, valid):
    data = {"messages": [{"role": r, "content": c} for r, c in messages]}
    if valid:
        ConversationExample.model_validate(data)
    else:
        with pytest.raises(ValidationError):
            ConversationExample.model_validate(data)


@pytest.mark.parametrize("fmt", ["jsonl", "json", "csv", "parquet"])
def test_exportacion(service, fmt):
    manifest = service.create(request())
    path = service.store.export(manifest.id, fmt)
    total = sum(manifest.counts.values())
    if fmt == "jsonl":
        rows = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    elif fmt == "json":
        rows = json.loads(path.read_text("utf-8"))
    elif fmt == "parquet":
        rows = pq.read_table(path).to_pylist()
    else:
        with path.open(encoding="utf-8", newline="") as file:
            rows = list(csv.DictReader(file))
    assert len(rows) == total
    train = service.store.export(manifest.id, fmt, "train")
    assert train != path and train.exists()


def test_conversaciones_no_van_a_csv(service):
    messages = [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]
    body = ExampleDatasetRequest(
        kind="conversation", name="chat", verified=True, rights=RIGHTS,
        examples=[{"messages": messages}],
    )  # fmt: skip
    manifest = service.create(body)
    with pytest.raises(EngineOperationError):
        service.store.export(manifest.id, "csv")
    assert service.store.export(manifest.id, "parquet").exists()


def test_api_y_panel(service, tmp_path):
    with TestClient(app) as client:
        app.state.datasets = service
        created = client.post(
            "/datasets", json={"kind": "document", "name": "api", "rights": RIGHTS}
        )
        assert created.status_code == 201
        dataset_id = created.json()["id"]
        assert client.get("/datasets").json()[0]["id"] == dataset_id
        assert len(client.get(f"/datasets/{dataset_id}/records?limit=3").json()) == 3
        download = client.get(f"/datasets/{dataset_id}/export?format=parquet&split=train")
        assert (
            download.status_code == 200 and "attachment" in download.headers["content-disposition"]
        )
        unconfirmed = {"kind": "document", "name": "x", "rights": {**RIGHTS, "confirmed": False}}
        refused = client.post("/datasets", json=unconfirmed)
        assert refused.status_code == 422
        headers = {"X-Requested-With": "web-data-engine"}
        form = {"name": "panel", "license": "CC0", "confirmed": "true", "min_quality": "0"}
        assert "Saldrían" in client.post("/ui/datasets/preview", data=form, headers=headers).text
        assert "Creado panel v1" in client.post("/ui/datasets", data=form, headers=headers).text
        missing = client.post("/ui/datasets", data={**form, "confirmed": ""}, headers=headers)
        assert "derechos" in missing.text
        assert "panel" in client.get("/ui/datasets").text


def test_paginas_casi_iguales_no_se_separan(tmp_path):
    """Con textos casi iguales en fuentes distintas, todo va a la misma division."""
    bronze, silver = BronzeStore(tmp_path), SilverStore(tmp_path)
    pipeline = ProcessingPipeline(bronze, silver)
    shared = " ".join(f"comun{j}" for j in range(120))
    for i in range(8):
        record = bronze.save(scraped(f"https://s{i}.example/", f"<p>{shared} final{i}</p>"))
        pipeline.process(record.id, CleaningRules())
    service = DatasetService(DatasetStore(tmp_path), SearchService(silver), None)
    manifest = service.create(request(filters={"include_duplicates": True}))
    assert manifest.near_duplicates_grouped == 7
    assert sum(1 for count in manifest.groups.values() if count) == 1
    assert len(manifest.warnings) == 2  # dos divisiones vacias, y se avisa
