import math
from datetime import UTC, datetime
from uuid import uuid4

import numpy as np
import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.algorithms.bm25 import BM25
from app.algorithms.cosine import dense_cosine, sparse_cosine
from app.algorithms.inverted_index import InvertedIndex
from app.algorithms.ranking import rank, reciprocal_rank_fusion
from app.algorithms.tfidf import TfIdf
from app.algorithms.tokenization import terms
from app.core.exceptions import NotConfiguredError
from app.main import app
from app.medallion.bronze import BronzeStore
from app.medallion.pipeline import ProcessingPipeline
from app.medallion.silver import SilverStore
from app.optimization.relevance_selector import RelevanceSelector
from app.parsers.html_parser import parse_html
from app.schemas.scraping import ErrorInfo, ScrapeResult
from app.schemas.search import SearchRequest
from app.schemas.silver import CleaningRules
from app.services.search import SearchService

TEXTS = [
    "El arbol B-tree ordena claves",
    "Los indices hash comparan igualdad",
    "Los indices B-tree e hash son indices",
    "",
]


def test_terminos():
    assert terms("Índices índice INDEXES index") == ["indic", "indic", "index", "index"]
    assert terms("B-Tree") == ["b", "tre", "b-tre"]
    assert terms("¿Cómo son los de la?") == [] and terms("") == []


@given(st.text())
def test_terminos_no_falla(text):
    assert all(terms(text))


def test_indice_invertido():
    index = InvertedIndex(TEXTS)
    assert index.size == 4 and index.lengths[3] == 0
    assert dict(index.postings["indic"]) == {1: 1, 2: 2}
    assert index.document_frequency("nada") == 0


def test_bm25_coincide_con_la_formula():
    index = InvertedIndex(TEXTS)
    average = sum(index.lengths) / 4
    n, f, length = 2, 2, index.lengths[2]
    idf = math.log(1 + (4 - n + 0.5) / (n + 0.5))
    expected = idf * f * 2.5 / (f + 1.5 * (0.25 + 0.75 * length / average))
    assert BM25(index).scores("índices")[2] == pytest.approx(expected)


def test_bm25_satura_y_penaliza_longitud():
    repeated = BM25(InvertedIndex(["x", "x x x x x x x x", "y"]), b=0).scores("x")
    assert repeated[0] < repeated[1] < 2.5 * repeated[0]
    length = BM25(InvertedIndex(["x a", "x a b c d e f g h", "y"])).scores("x")
    assert length[0] > length[1]
    for arguments in ({"k1": -1}, {"b": 2}):
        with pytest.raises(ValueError):
            BM25(InvertedIndex([]), **arguments)


def test_tfidf_coincide_con_coseno():
    index = InvertedIndex(TEXTS)
    model = TfIdf(index)

    def vector(text):
        found = terms(text)
        return {t: (1 + math.log(found.count(t))) * model._idf(t) for t in found}

    scores = model.scores("indices hash")
    for position in (1, 2):
        expected = sparse_cosine(vector("indices hash"), vector(TEXTS[position]))
        assert scores[position] == pytest.approx(expected)
    assert model.scores(TEXTS[0])[0] == pytest.approx(1)
    assert set(scores) == {1, 2}


@given(st.lists(st.text(alphabet="ab c", max_size=20), max_size=6), st.text("ab c", max_size=8))
def test_puntuaciones_validas(texts, query):
    index = InvertedIndex(texts)
    for scores in (BM25(index).scores(query), TfIdf(index).scores(query)):
        assert all(v > 0 and math.isfinite(v) for v in scores.values())
    assert all(v <= 1 + 1e-9 for v in TfIdf(index).scores(query).values())


def test_coseno():
    assert sparse_cosine({"a": 1}, {"a": 5}) == 1 and sparse_cosine({}, {"a": 1}) == 0
    values = dense_cosine(np.array([1.0, 0]), np.array([[2.0, 0], [0, 1], [0, 0], [-1, 0]]))
    assert values.tolist() == [1, 0, 0, -1]


def test_fusion():
    assert rank({3: 1.0, 1: 1.0, 2: 5.0}) == [2, 1, 3]
    fused = reciprocal_rank_fusion([[1, 2], [2, 3]])
    assert fused[2] == pytest.approx(1 / 62 + 1 / 61)
    assert rank(fused)[0] == 2 and reciprocal_rank_fusion([]) == {}


def scraped(body, url="https://a.example/x", title="Doc"):
    html = f"<html lang=es><head><title>{title}</title></head><body>{body}</body></html>"
    return ScrapeResult(
        url=url, final_url=url, status="success", http_status=200, content_type="text/html",
        raw_body=html.encode(), rendered_html=html, document=parse_html(html, url),
        started_at=datetime.now(UTC), duration_ms=1,
    )  # fmt: skip


BODY = """<h1>Índices</h1><p>Introducción general.</p><h2>B-Tree</h2><p>Ordena claves y admite
rangos.</p><h2>Hash</h2><p>Solo admite igualdad.</p>"""


@pytest.fixture
def env(tmp_path):
    bronze, silver = BronzeStore(tmp_path), SilverStore(tmp_path)
    return bronze, silver, ProcessingPipeline(bronze, silver), SearchService(silver)


def add(env, body=BODY, **extra):
    bronze, _, pipeline, _ = env
    return pipeline.process(bronze.save(scraped(body, **extra)).id, CleaningRules())


@pytest.mark.parametrize("method", ["tfidf", "bm25", "hybrid"])
def test_encuentra_la_seccion_con_referencias(env, method):
    doc = add(env)
    response = env[3].search(SearchRequest(query="¿Cómo funcionan los índices B-Tree?",
                                           method=method))  # fmt: skip
    hit = response.hits[0]
    assert hit.heading_path == ["Índices", "B-Tree"] and "Ordena claves" in hit.text
    assert (hit.silver_id, hit.bronze_id, hit.url) == (doc.id, doc.bronze_document_id, doc.url)
    assert [doc.blocks[p].text for p in hit.block_positions][0] == "B-Tree"
    assert hit.position == 1 and response.matched >= len(response.hits)
    assert [h.score for h in response.hits] == sorted(h.score for h in response.hits)[::-1]


def test_hibrido_informa_de_cada_puesto(env):
    add(env)
    hit = env[3].search(SearchRequest(query="hash igualdad")).hits[0]
    assert hit.ranks == {"bm25": 1, "tfidf": 1}


def test_sin_resultados(env):
    assert env[3].search(SearchRequest(query="algo")).hits == []
    add(env)
    assert env[3].search(SearchRequest(query="inexistente")).matched == 0
    assert env[3].search(SearchRequest(query="de la")).warnings == ["no_searchable_terms"]


def test_copias_y_versiones(env):
    bronze, _, pipeline, service = env
    first = add(env)
    add(env, url="https://b.example/")
    pipeline.process(first.bronze_document_id, CleaningRules())  # nueva version
    assert service.search(SearchRequest(query="hash")).documents == 1
    both = service.search(SearchRequest(query="hash", include_duplicates=True))
    assert both.documents == 2
    chosen = service.search(SearchRequest(query="hash", silver_ids=[first.id]))
    assert chosen.hits[0].silver_id == first.id


def test_indice_se_actualiza_al_anadir(env):
    add(env)
    service = env[3]
    service.search(SearchRequest(query="hash"))
    before = service._cache[1]
    service.search(SearchRequest(query="otra"))
    assert service._cache[1] is before
    add(env, "<h1>Nuevo</h1><p>vacuum</p>", url="https://c.example/")
    assert service.search(SearchRequest(query="vacuum")).hits


class ToyEmbedder:
    """Solo para probar la integracion: cuenta letras."""

    def encode(self, texts):
        return np.array([[t.count("z"), t.count("q"), 1e-9] for t in texts], dtype=float)


def test_embeddings_opcionales(env):
    doc = add(env, "<h1>a</h1><p>zzz</p><h1>b</h1><p>qqq</p>")
    with pytest.raises(NotConfiguredError):
        RelevanceSelector([doc], "heading", 50).search("z", "embeddings", 3)
    selector = RelevanceSelector([doc], "heading", 50, ToyEmbedder())
    hits, _ = selector.search("zz", "embeddings", 1)
    assert "zzz" in hits[0].passage.chunk.text
    assert "embeddings" in selector.search("zz", "hybrid", 1)[0][0].ranks


def test_validacion():
    for bad in ({"query": "  "}, {"query": "a", "top_k": 0}, {"query": "a", "method": "magia"}):
        with pytest.raises(ValidationError):
            SearchRequest(**bad)


class FakeScraper:
    def __init__(self, result):
        self.result = result

    async def scrape(self, url):
        return self.result

    async def close(self):
        pass


def test_api(env):
    bronze, silver, pipeline, service = env
    with TestClient(app) as client:
        state = app.state
        state.bronze, state.silver, state.pipeline, state.search = bronze, silver, pipeline, service
        real = state.scraper
        state.scraper = FakeScraper(scraped(BODY))
        body = {"query": "índices hash", "url": "https://a.example/x", "top_k": 1}
        response = client.post("/search", json=body).json()
        assert response["hits"][0]["heading_path"][-1] == "Hash"
        embeddings = client.post("/search", json={"query": "a", "method": "embeddings"})
        assert embeddings.status_code == 503
        missing = client.post("/search", json={"query": "a", "silver_ids": [str(uuid4())]})
        assert missing.status_code == 404
        state.scraper = FakeScraper(
            ScrapeResult(
                url="x",
                status="failed",
                started_at=datetime.now(UTC),
                duration_ms=0,
                error=ErrorInfo(code="timeout", message=""),
            )  # fmt: skip
        )
        assert client.post("/search", json=body).status_code == 502
        state.scraper = real
