import gzip

import pytest

from app.core.exceptions import (
    DocumentTooLargeError,
    FetchError,
    InvalidURLError,
    RobotsDisallowedError,
    ScrapeTimeoutError,
    TooManyRedirectsError,
    UnsafeDestinationError,
)
from app.scraping.rate_limiter import HostRateLimiter
from app.scraping.retry_policy import run_with_retries
from app.scraping.robots import RobotsPolicy
from app.scraping.safe_fetcher import SafeFetcher


@pytest.fixture
async def fetcher(settings):
    value = SafeFetcher(settings)
    yield value
    await value.close()


async def test_redirecciones(site, fetcher):
    site.html("/a", "", 302, Location="/b")
    site.html("/b", "<p>ok")
    result = await fetcher.fetch(site.url + "/a")
    assert result.final_url == site.url + "/b" and result.redirects == [site.url + "/b"]


@pytest.mark.parametrize(
    "target,error",
    [
        ("http://127.0.0.1/", UnsafeDestinationError),
        ("http://169.254.169.254/latest", UnsafeDestinationError),
        ("http://127.0.0.1:5432/", UnsafeDestinationError),
        ("file:///etc/passwd", InvalidURLError),
        ("http://[::1", FetchError),
    ],
)
async def test_redireccion_insegura(site, fetcher, target, error):
    site.html("/a", "", 302, Location=target)
    with pytest.raises(error):
        await fetcher.fetch(site.url + "/a")


async def test_bucle_de_redirecciones(site, fetcher):
    site.html("/a", "", 302, Location="/a")
    with pytest.raises(TooManyRedirectsError):
        await fetcher.fetch(site.url + "/a")


async def test_limite_de_bytes_y_bomba_gzip(site, fetcher):
    site.html("/grande", b"x" * 2000)
    site.html("/gzip", gzip.compress(b"x" * 1_000_000), **{"Content-Encoding": "gzip"})
    for path in ("/grande", "/gzip"):
        with pytest.raises(DocumentTooLargeError):
            await fetcher.fetch(site.url + path, max_bytes=1500)


async def test_timeout(site, settings):
    site.slow("/lento", 2)
    fetcher = SafeFetcher(settings.model_copy(update={"page_timeout_seconds": 0.3}))
    with pytest.raises(ScrapeTimeoutError):
        await fetcher.fetch(site.url + "/lento")
    await fetcher.close()


async def test_no_conserva_cookies(site, fetcher):
    site.html("/a", "x", **{"Set-Cookie": "s=1"})
    await fetcher.fetch(site.url + "/a")
    assert not list(fetcher._client.cookies.jar)


async def test_robots(site, fetcher):
    robots = RobotsPolicy(fetcher, "WebDataEngine/0.1")
    site.html("/robots.txt", "User-agent: *\nDisallow: /privado\nCrawl-delay: 2")
    assert await robots.check(site.url + "/publico") == 2
    with pytest.raises(RobotsDisallowedError):
        await robots.check(site.url + "/privado/x")


@pytest.mark.parametrize("status,allowed", [(404, True), (500, False)])
async def test_robots_no_disponible(site, fetcher, status, allowed):
    site.html("/robots.txt", "x", status)
    robots = RobotsPolicy(fetcher, "WebDataEngine/0.1")
    if allowed:
        await robots.check(site.url + "/a")
    else:
        with pytest.raises(RobotsDisallowedError):
            await robots.check(site.url + "/a")


async def test_reintentos_limitados():
    calls = []

    async def transient():
        calls.append(1)
        raise FetchError("x")

    with pytest.raises(FetchError):
        await run_with_retries(transient, 2, 0)
    assert len(calls) == 3


async def test_no_reintenta_errores_permanentes():
    calls = []

    async def permanent():
        calls.append(1)
        raise UnsafeDestinationError("x")

    with pytest.raises(UnsafeDestinationError):
        await run_with_retries(permanent, 5, 0)
    assert len(calls) == 1


async def test_limite_por_host(monkeypatch):
    waits = []

    async def fake_sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr("app.scraping.rate_limiter.asyncio.sleep", fake_sleep)
    limiter = HostRateLimiter(1)
    for host in ("a", "a", "b"):
        await limiter.wait(host)
    assert len(waits) == 1 and 0.9 < waits[0] <= 1
