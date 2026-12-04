import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas.scraping import ParsedDocument, ScrapeResult
from app.scraping.crawler import crawl
from app.scraping.scraper import Scraper


@pytest.mark.parametrize(
    "url,code",
    [("nada", "invalid_url"), ("http://127.0.0.1/", "unsafe_destination"),
     ("http://localhost:5432/", "unsafe_destination")],
)  # fmt: skip
async def test_errores_controlados(settings, url, code):
    scraper = Scraper(settings)
    result = await scraper.scrape(url)
    assert result.status == "failed" and result.error.code == code
    await scraper.close()


async def test_contenido_no_soportado(site, settings):
    site.html("/pdf", b"%PDF", **{"Content-Type": "application/pdf"})
    scraper = Scraper(settings)
    result = await scraper.scrape(site.url + "/pdf")
    assert result.error.code == "unsupported_content" and result.attempts == 1
    await scraper.close()


async def test_lightpanda_caido(site, settings):
    site.html("/", "<p>x")
    scraper = Scraper(
        settings.model_copy(update={"lightpanda_cdp_url": "ws://127.0.0.1:1", "max_retries": 1})
    )
    result = await scraper.scrape(site.url + "/")
    assert result.error.code == "browser_unavailable" and result.attempts == 2
    await scraper.close()


def _page(url, links, rel=()):
    empty = dict.fromkeys(["title", "language", "canonical_url"])
    lists = {k: [] for k in ["headings", "tables", "lists", "images", "json_ld"]}
    document = ParsedDocument(
        **empty, **lists, metadata={}, text="",
        links=[{"url": u, "text": "", "rel": list(rel), "internal": True} for u in links],
    )  # fmt: skip
    return ScrapeResult(
        url=url, final_url=url, status="success", document=document,
        started_at="2026-01-01T00:00:00Z", duration_ms=0,
    )  # fmt: skip


class FakeScraper:
    graph = {
        "http://a/": ["http://a/1", "http://a/2", "http://otro/"],
        "http://a/1": ["http://a/", "http://a/3"],
        "http://a/2": ["http://a/3"],
        "http://a/3": [],
    }

    async def scrape_many(self, urls):
        return [_page(u, self.graph[u]) for u in urls]


async def test_crawl_profundidad_y_dominio():
    result = await crawl(FakeScraper(), "http://a/", 1, 10)
    assert [p.url for p in result.pages] == ["http://a/", "http://a/1", "http://a/2"]
    result = await crawl(FakeScraper(), "http://a/", 3, 10)
    assert [p.url for p in result.pages][-1] == "http://a/3" and len(result.pages) == 4
    assert result.stopped_by == "exhausted"


async def test_crawl_limite_de_paginas():
    result = await crawl(FakeScraper(), "http://a/", 3, 2)
    assert len(result.pages) == 2 and result.stopped_by == "max_pages"


def test_api():
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        response = client.post("/scrape", json={"url": "http://10.0.0.1/"})
        assert response.json()["error"]["code"] == "unsafe_destination"
        assert client.post("/scrape/batch", json={"urls": []}).status_code == 422
        assert client.get("/health", headers={"Host": "malo.example"}).status_code == 400
