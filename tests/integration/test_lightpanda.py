"""Pruebas contra Lightpanda real y un sitio local. Ejecutar: pytest -m integration"""

import asyncio
import time

import pytest

from app.medallion.bronze import BronzeStore
from app.medallion.pipeline import store_bronze
from app.parsers.html_parser import parse_html
from app.scraping.crawler import crawl
from app.scraping.scraper import Scraper

from ..conftest import Site

pytestmark = pytest.mark.integration


@pytest.fixture
async def scraper(settings):
    value = Scraper(settings)
    yield value
    await value.close()


async def test_salud(scraper):
    assert (await scraper.browsers.health())["browser"].startswith("Lightpanda")


async def test_extrae_dom_generado_por_js(site, scraper, article):
    site.html("/", article)
    result = await scraper.scrape(site.url + "/")
    assert result.status == "success", result.error
    assert "generado por js" in result.document.text
    assert "sin js" in result.source_html and "generado por js" in result.rendered_html
    assert result.document.title == "Índices B-Tree"
    assert len(result.content_hash) == 64


@pytest.mark.parametrize("status", [404, 500])
async def test_estado_http(site, scraper, status):
    site.html("/e", "<p>error</p>", status)
    result = await scraper.scrape(site.url + "/e")
    assert result.status == "http_error" and result.http_status == status


async def test_503_se_reintenta(site, scraper):
    answers = [(503, {}, b"<p>no"), (200, {}, b"<p>ahora si")]
    site.routes["/r"] = lambda: answers.pop(0)
    result = await scraper.scrape(site.url + "/r")
    assert result.status == "success" and result.attempts == 2


async def test_html_vacio(site, scraper):
    site.html("/v", "")
    result = await scraper.scrape(site.url + "/v")
    assert result.status == "success", result.error
    assert "no_visible_text" in result.warnings


async def test_la_pagina_no_alcanza_el_anfitrion(site, scraper):
    """El canario simula un servicio interno visible desde el contenedor de Lightpanda."""
    canary = Site()
    base = f"//host.docker.internal:{canary.port}"
    site.html(
        "/x",
        f"""<h1>ok</h1><img src="http:{base}/img"><iframe src="http:{base}/if">
      </iframe><script src="http:{base}/js"></script><script>
      for (const f of [() => fetch('http:{base}/fetch'), () => new WebSocket('ws:{base}/ws'),
        () => new EventSource('http:{base}/es'), () => navigator.sendBeacon('http:{base}/b'),
        () => {{ const x = new XMLHttpRequest(); x.open('GET', 'http:{base}/xhr'); x.send() }},
        () => new (document.createElement('iframe').contentWindow.WebSocket)('ws:{base}/ws2'),
        () => {{ const i = document.createElement('iframe'); document.body.appendChild(i);
                 new i.contentWindow.WebSocket('ws:{base}/ws3') }}
      ]) {{ try {{ f() }} catch (e) {{}} }}</script>""",
    )
    result = await scraper.scrape(site.url + "/x")
    await asyncio.sleep(0.5)
    assert result.status == "success", result.error
    assert result.blocked_subrequests >= 2
    assert canary.hits == []
    canary.server.shutdown()


async def test_redireccion_js_a_red_interna(site, scraper):
    canary = Site()
    target = f"http://host.docker.internal:{canary.port}/loc"
    site.html("/j", f"<script>location.href='{target}'</script>")
    await scraper.scrape(site.url + "/j")
    assert canary.hits == []
    canary.server.shutdown()


async def test_concurrencia_limitada_y_orden(site, scraper):
    active, peak = 0, 0

    def respond():
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        time.sleep(0.2)
        active -= 1
        return 200, {}, b"<p>ok"

    urls = [f"{site.url}/p{i}" for i in range(12)]
    for i in range(12):
        site.routes[f"/p{i}"] = respond
    results = await scraper.scrape_many(urls)
    assert [r.url for r in results] == urls
    assert all(r.status == "success" for r in results)
    assert 1 < peak <= scraper.settings.max_concurrent_pages


async def test_libera_conexiones(site, scraper):
    site.html("/", "<p>ok")
    for _ in range(20):  # mas que las 16 conexiones que admite Lightpanda
        assert (await scraper.scrape(site.url + "/")).status == "success"


async def test_crawl(site, scraper):
    site.html("/", '<a href="/a">a</a><a href="/b">b</a><a href="https://otro.example/">x</a>')
    site.html("/a", '<a href="/">i</a>')
    site.html("/b", "<p>b")
    result = await crawl(scraper, site.url + "/", 2, 10)
    assert sorted(p.url.removeprefix(site.url) for p in result.pages) == ["/", "/a", "/b"]


async def test_documento_mayor_que_mensaje_cdp(site, scraper):
    site.html("/g", "<h1>grande</h1><p>" + "x" * 900_000)
    result = await scraper.scrape(site.url + "/g")
    assert result.status == "success" and result.document.headings[0].text == "grande"
    assert "not_rendered_cdp_limit" in result.warnings and result.rendered_html is None


async def test_script_mayor_que_mensaje_cdp(site, scraper):
    site.html("/s.js", "//" + "x" * 900_000, **{"Content-Type": "text/javascript"})
    site.html("/", "<h1>ok</h1><script src='/s.js'></script>")
    result = await scraper.scrape(site.url + "/")
    assert result.status == "success", result.error
    assert "oversized_subrequest" in result.warnings


async def test_documento_en_el_limite_cdp(site, scraper):
    site.html("/l", "x" * scraper.settings.cdp_max_body_bytes)
    result = await scraper.scrape(site.url + "/l")
    assert result.status == "success" and result.rendered_html


async def test_extraccion_a_bronze_es_fiel(site, scraper, article, tmp_path):
    body = article.encode()
    site.html("/", body)
    store = BronzeStore(tmp_path)
    result = await store_bronze(store, await scraper.scrape(site.url + "/"))
    record = store.get(result.bronze_id)
    assert store.read_raw(record) == body
    rebuilt = parse_html(store.read_rendered(record).decode(), record.final_url)
    assert rebuilt == result.document


async def test_unicode_incompleto_generado_por_js(site, scraper, tmp_path):
    site.html("/u", "<p id=a>x</p><script>a.textContent='a\\ud800b \\ud83d\\ude00'</script>")
    store = BronzeStore(tmp_path)
    result = await store_bronze(store, await scraper.scrape(site.url + "/u"))
    assert result.status == "success", result.error
    assert result.document.text.startswith("a") and "😀" in result.document.text
    assert store.read_rendered(store.get(result.bronze_id)).decode("utf-8")
