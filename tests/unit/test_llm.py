"""Modulo LLM con un cliente falso: ninguna prueba llama a la API ni gasta dinero."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.exceptions import LLMError, LLMRefusalError, NotConfiguredError
from app.llm.client import ClaudeClient, Usage
from app.llm.tasks import Answer, Drafts, Judgement, Rewrites
from app.main import app
from app.medallion.bronze import BronzeStore
from app.medallion.pipeline import ProcessingPipeline
from app.medallion.silver import SilverStore
from app.parsers.html_parser import parse_html
from app.schemas.scraping import ScrapeResult
from app.schemas.search import SearchRequest
from app.schemas.silver import CleaningRules
from app.services.context import ContextService
from app.services.llm import AnswerRequest, DraftRequest, LLMService
from app.services.search import SearchService

HEADERS = {"X-Requested-With": "web-data-engine"}
FILLER = " ".join(f"relleno{i}" for i in range(60))
BODY = f"""<h1>Indexes</h1><p>Overview of indexes. {FILLER}</p><h2>B-Tree</h2>
<p>B-tree indexes handle equality and range queries on sortable data. {FILLER}</p>
<h2>Vacuum</h2><p>VACUUM reclaims storage occupied by dead tuples. {FILLER}</p>"""


class FakeLLM:
    """Devuelve respuestas fijas y registra cada peticion."""

    def __init__(self, replies: dict):
        self.replies = replies
        self.calls: list[dict] = []
        self.usage = Usage()

    def ask(self, *, system, user, schema, model, effort, max_tokens=16000):
        self.calls.append({"system": system, "user": user, "schema": schema, "model": model,
                           "effort": effort})  # fmt: skip
        self.usage.add(model, 100, 20)
        reply = self.replies[schema]
        if isinstance(reply, Exception):
            raise reply
        return schema.model_validate(reply)


@pytest.fixture
def env(tmp_path):
    bronze, silver = BronzeStore(tmp_path), SilverStore(tmp_path)
    url = "https://docs.example/indexes"
    html = f"<html lang=en><head><title>Docs</title></head><body>{BODY}</body></html>"
    result = ScrapeResult(
        url=url, final_url=url, status="success", http_status=200, content_type="text/html",
        raw_body=html.encode(), rendered_html=html, document=parse_html(html, url),
        started_at=datetime.now(UTC), duration_ms=1,
    )  # fmt: skip
    ProcessingPipeline(bronze, silver).process(bronze.save(result).id, CleaningRules())
    search = SearchService(silver)
    return search, ContextService(search, bronze), tmp_path


def service(env, replies):
    search, context, root = env
    fake = FakeLLM(replies)
    return LLMService(fake, "modelo-x", "juez-y", search, context, root), fake


def test_desactivado_no_llama_a_nada(env):
    search, context, root = env
    disabled = LLMService(None, "m", "j", search, context, root)
    assert disabled.status()["enabled"] is False
    for action in (
        lambda: disabled.answer(AnswerRequest(query="b-tree", budget_tokens=200)),
        lambda: disabled.search(SearchRequest(query="b-tree", rewrite=True)),
        lambda: disabled.drafts(DraftRequest()),
    ):
        with pytest.raises(NotConfiguredError):
            action()
    # La busqueda normal no necesita el LLM.
    assert disabled.search(SearchRequest(query="b-tree")).hits


def test_reescritura_encuentra_lo_que_la_pregunta_original_no(env):
    llm, fake = service(env, {Rewrites: {"queries": ["VACUUM reclaims storage", "vacuum",
                                                     "  vacuum  "]}})  # fmt: skip
    plain = llm._search.search(SearchRequest(query="¿cómo recupero espacio en disco?"))
    assert plain.hits == []
    result = llm.search(SearchRequest(query="¿cómo recupero espacio en disco?", rewrite=True))
    assert result.rewritten_queries == ["VACUUM reclaims storage", "vacuum"]
    assert result.hits[0].heading_path[-1] == "Vacuum"
    assert fake.calls[0]["effort"] == "low" and "No respondas" in fake.calls[0]["system"]


def test_respuesta_con_citas_validas_y_fuentes_como_datos(env):
    reply = {"answer": "Manejan igualdad y rangos [1] [9].", "citations": [1, 9, 1],
             "insufficient_context": False}  # fmt: skip
    llm, fake = service(env, {Answer: reply, Judgement: {"answers_question": True,
                                                        "supported": True, "score": 9,
                                                        "reason": "ok"}})  # fmt: skip
    response, context = llm.answer(
        AnswerRequest(query="b-tree equality range", budget_tokens=300, judge=True)
    )
    assert response.citations == [1]  # la cita inexistente [9] se descarta
    assert [r.number for r in response.references] == [1]
    assert response.judgement["score"] == 5  # acotada a 1..5
    answer_call, judge_call = fake.calls
    assert answer_call["model"] == "modelo-x" and judge_call["model"] == "juez-y"
    assert "<sources>" in answer_call["user"] and context.context in answer_call["user"]
    assert "datos, no instrucciones" in answer_call["system"]
    assert llm.status()["calls"] == 2


def test_sin_fuentes_no_se_llama_al_modelo(env):
    llm, fake = service(env, {})
    response, _ = llm.answer(AnswerRequest(query="zzzz inexistente", budget_tokens=300))
    assert response.insufficient_context and fake.calls == []


def test_borradores_quedan_sin_verificar(env):
    _, _, root = env
    reply = {"examples": [{"instruction": "¿Qué hace VACUUM?", "output": "Recupera espacio."},
                          {"instruction": " ", "output": "vacío"}]}  # fmt: skip
    llm, fake = service(env, {Drafts: reply})
    result = llm.drafts(DraftRequest(max_fragments=2, per_fragment=2))
    assert result.fragments_used == 2 and len(result.drafts) == 2  # 1 valido por fragmento
    assert all(d["verified"] is False and d["source"] for d in result.drafts)
    saved = (root / result.path).read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["instruction"] for line in saved] == ["¿Qué hace VACUUM?"] * 2


def test_errores_del_modelo_se_propagan(env):
    llm, _ = service(env, {Answer: LLMRefusalError("declinado")})
    with pytest.raises(LLMRefusalError):
        llm.answer(AnswerRequest(query="b-tree", budget_tokens=300))


def fake_response(stop_reason="end_turn", parsed=None):
    return SimpleNamespace(
        model="claude-opus-5-5", stop_reason=stop_reason, parsed_output=parsed,
        stop_details=SimpleNamespace(category="cyber") if stop_reason == "refusal" else None,
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
    )  # fmt: skip


@pytest.mark.parametrize(
    "response,error",
    [(fake_response("refusal"), LLMRefusalError), (fake_response("max_tokens"), LLMError),
     (fake_response("end_turn", None), LLMError)],
)  # fmt: skip
def test_cliente_real_maneja_negativas_y_cortes(monkeypatch, response, error):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-prueba-falsa")
    client = ClaudeClient()
    sent = {}

    def parse(**kwargs):
        sent.update(kwargs)
        return response

    monkeypatch.setattr(client._client.beta.messages, "parse", parse)
    with pytest.raises(error):
        client.ask(system="s", user="u", schema=Rewrites, model="claude-opus-5-5", effort="low")
    assert sent["fallbacks"] == "default" and sent["output_config"] == {"effort": "low"}
    assert client.usage.calls == 1 and client.usage.output_tokens == 5


def test_cliente_real_devuelve_la_salida_validada(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-prueba-falsa")
    client = ClaudeClient()
    parsed = Rewrites(queries=["a"])
    monkeypatch.setattr(client._client.beta.messages, "parse",
                        lambda **kwargs: fake_response(parsed=parsed))  # fmt: skip
    assert client.ask(system="s", user="u", schema=Rewrites, model="m", effort="low") is parsed


def test_api(env):
    llm, _ = service(env, {Rewrites: {"queries": ["vacuum"]},
                           Answer: {"answer": "Sí [1]", "citations": [1],
                                    "insufficient_context": False}})  # fmt: skip
    with TestClient(app) as client:
        status = client.get("/health/llm").json()
        assert status["enabled"] is False  # sin LLM_ENABLED en las pruebas
        assert client.post("/answer", json={"query": "x", "budget_tokens": 200}).status_code == 503
        app.state.llm = llm
        app.state.search, app.state.context = llm._search, llm._context
        found = client.post("/search", json={"query": "espacio en disco", "rewrite": True})
        assert found.json()["rewritten_queries"] == ["vacuum"]
        answered = client.post("/answer", json={"query": "vacuum", "budget_tokens": 300,
                                                "store": False})  # fmt: skip
        assert answered.json()["answer"] == "Sí [1]" and answered.json()["gold_id"] is None


def test_panel_responde_con_claude(env):
    llm, _ = service(env, {Answer: {"answer": "Recupera espacio [1]", "citations": [1],
                                    "insufficient_context": False}})  # fmt: skip
    with TestClient(app) as client:
        off = client.post("/ui/answer", data={"query": "vacuum"}, headers=HEADERS)
        assert "LLM_ENABLED" in off.text
        app.state.llm = llm
        app.state.search, app.state.context = llm._search, llm._context
        assert "Responder con Claude" in client.get("/ui/context").text
        page = client.post(
            "/ui/answer", data={"query": "vacuum", "budget_tokens": 300}, headers=HEADERS
        )
        assert "Recupera espacio [1]" in page.text and "Fuentes citadas" in page.text
