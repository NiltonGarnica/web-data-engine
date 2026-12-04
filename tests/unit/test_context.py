import itertools
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from app.main import app
from app.medallion.bronze import BronzeStore
from app.medallion.pipeline import ProcessingPipeline
from app.medallion.silver import SilverStore
from app.optimization.context_optimizer import (
    Candidate,
    Weights,
    knapsack,
    make_candidate,
    overlap,
    select,
)
from app.optimization.token_counter import ApproximateCounter
from app.parsers.html_parser import parse_html
from app.schemas.context import ContextRequest
from app.schemas.scraping import ScrapeResult
from app.schemas.silver import CleaningRules
from app.services.context import ContextService
from app.services.search import SearchService

COUNTER = ApproximateCounter()
METHODS = ["aco", "mmr", "relevance", "knapsack", "first"]


def candidate(position, tokens, relevance, words="", quality=0.5):
    return make_candidate(position, words or f"palabra{position}", tokens, relevance, quality)


def test_contador_aproximado():
    assert COUNTER.count("") == 0 and COUNTER.count("hola") == 1
    assert COUNTER.count("internacionalización, ¿no?") == 9
    assert not COUNTER.exact


@given(st.text(max_size=200), st.integers(0, 200))
def test_un_prefijo_nunca_cuenta_mas(text, cut):
    assert COUNTER.count(text[:cut]) <= COUNTER.count(text)


ITEMS = st.lists(
    st.tuples(st.integers(1, 40), st.floats(0, 1), st.sampled_from(["a b", "a c", "d e f"])),
    max_size=12,
)


@settings(max_examples=150)
@given(ITEMS, st.integers(1, 100), st.sampled_from(METHODS))
def test_nunca_supera_el_presupuesto(values, budget, method):
    items = [candidate(i, t, r, w) for i, (t, r, w) in enumerate(values)]
    chosen = select(items, budget, method)
    assert sum(c.tokens for c in chosen) <= budget
    assert [c.position for c in chosen] == sorted(c.position for c in chosen)
    assert len({c.position for c in chosen}) == len(chosen)
    if method != "first":
        assert all(c.relevance > 0 for c in chosen)


@settings(max_examples=100)
@given(st.lists(st.tuples(st.integers(1, 15), st.floats(0.01, 1)), max_size=9),
       st.integers(1, 40))  # fmt: skip
def test_mochila_es_optima(values, budget):
    items = [candidate(i, t, r) for i, (t, r) in enumerate(values)]
    scores = [c.relevance for c in items]
    best = max(
        (sum(scores[i] for i in combo)
         for size in range(len(items) + 1)
         for combo in itertools.combinations(range(len(items)), size)
         if sum(items[i].tokens for i in combo) <= budget),
        default=0,
    )  # fmt: skip
    chosen = knapsack(items, budget, scores)
    assert sum(c.relevance for c in chosen) == pytest.approx(best)


def test_primeros_y_mas_relevantes():
    items = [candidate(0, 5, 0.1), candidate(1, 5, 0.9), candidate(2, 5, 0.0), candidate(3, 5, 0.8)]
    assert [c.position for c in select(items, 10, "first")] == [0, 1]
    assert [c.position for c in select(items, 10, "relevance")] == [1, 3]
    assert select(items, 4, "relevance") == []


def test_redundancia():
    same = "uno dos tres cuatro"
    items = [candidate(0, 5, 1.0, same), candidate(1, 5, 0.95, same),
             candidate(2, 5, 0.6, "cinco seis siete")]  # fmt: skip
    assert overlap(items[0], items[1]) == 1
    assert [c.position for c in select(items, 10, "relevance")] == [0, 1]
    for method in ("mmr", "aco"):
        assert [c.position for c in select(items, 10, method)] == [0, 2]


def test_aco_prefiere_ganancia_por_token():
    items = [candidate(0, 50, 1.0, "a"), candidate(1, 10, 0.9, "b"), candidate(2, 10, 0.9, "c")]
    assert [c.position for c in select(items, 50, "aco")] == [1, 2]
    assert [c.position for c in select(items, 50, "relevance")] == [0]


def test_aco_compara_con_el_mejor_elemento_suelto():
    items = [candidate(0, 2, 0.05, "a"), candidate(1, 10, 1.0, "b")]
    assert [c.position for c in select(items, 10, "aco", Weights(0.7, 0, 0, 0))] == [1]


def test_parametros_invalidos():
    with pytest.raises(ValueError):
        select([], 0)
    with pytest.raises(ValueError):
        select([], 5, "magia")
    with pytest.raises(ValidationError):
        ContextRequest(query=" ", budget_tokens=10)
    assert Candidate(0, 0, 1, 1, frozenset()).density == 0


FILLER = " ".join(f"relleno{i}" for i in range(80))
BODY = f"""<h1>Índices</h1><p>Introducción general a los índices. {FILLER}</p><h2>B-Tree</h2>
<p>Los índices B-Tree ordenan claves y admiten rangos.</p><h2>Hash</h2><p>Solo igualdad.</p>
<h2>Otros</h2><p>{FILLER}</p>"""
SMALL = "<h1>Hash</h1><p>Solo igualdad.</p>"


def make_service(tmp_path, body):
    bronze, silver = BronzeStore(tmp_path), SilverStore(tmp_path)
    url = "https://a.example/x"
    html = f"<html><head><title>Doc</title></head><body><nav>menú</nav>{body}</body></html>"
    result = ScrapeResult(
        url=url, final_url=url, status="success", http_status=200, content_type="text/html",
        raw_body=html.encode(), rendered_html=html, document=parse_html(html, url),
        started_at=datetime.now(UTC), duration_ms=1,
    )  # fmt: skip
    ProcessingPipeline(bronze, silver).process(bronze.save(result).id, CleaningRules())
    return ContextService(SearchService(silver), bronze)


@pytest.fixture
def service(tmp_path):
    return make_service(tmp_path, BODY)


@pytest.mark.parametrize("method", METHODS)
def test_contexto_trazable_y_dentro_del_presupuesto(service, method):
    response = service.build(
        ContextRequest(query="índices B-Tree", budget_tokens=60, method=method, chunk_tokens=30)
    )
    assert response.tokens.selected <= 60
    assert COUNTER.count(response.context) == response.tokens.selected
    stages = response.tokens
    assert stages.raw_html > stages.visible_text >= stages.cleaned
    assert not response.whole_documents and stages.selected < stages.cleaned
    for reference in response.references:
        assert f"[{reference.number}]" in response.context and reference.url in response.context
    if method != "first":
        assert "B-Tree" in response.references[0].heading_path


def test_api(service):
    with TestClient(app) as client:
        app.state.context = service
        response = client.post(
            "/optimize-context", json={"query": "hash igualdad", "budget_tokens": 60}
        )
        assert response.status_code == 200 and response.json()["method"] == "mmr"
        assert "Solo igualdad" in response.json()["context"]
        assert (
            client.post("/optimize-context", json={"query": "a", "budget_tokens": 1}).status_code
            == 422
        )


def test_documento_completo_si_cabe_y_es_mas_barato(tmp_path):
    response = make_service(tmp_path, SMALL).build(ContextRequest(query="hash", budget_tokens=500))
    assert response.whole_documents and "Solo igualdad" in response.context
    assert response.references[0].heading_path == []
