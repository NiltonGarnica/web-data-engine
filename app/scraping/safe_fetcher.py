"""Unico punto de salida a Internet.

La IP se valida y se usa en el mismo momento de conectar, de modo que no existe una segunda
resolucion DNS que un atacante pueda cambiar (DNS rebinding). El nombre original se conserva
para la cabecera Host, SNI y la verificacion del certificado TLS.
"""

import http.cookiejar
import ssl
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from urllib.parse import urljoin

import certifi
import httpcore
import httpx

from app.config import Settings
from app.core.exceptions import (
    DocumentTooLargeError,
    FetchError,
    InvalidURLError,
    ScrapeTimeoutError,
    TooManyRedirectsError,
)
from app.core.security import DestinationGuard, normalize_url

REDIRECT_CODES = {301, 302, 303, 307, 308}
HopCallback = Callable[[str], Awaitable[None]]


@dataclass(frozen=True)
class FetchResult:
    url: str
    final_url: str
    status: int
    headers: dict[str, str]
    body: bytes
    redirects: list[str] = field(default_factory=list)

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "").split(";")[0].strip().lower()


def _ssl_context() -> ssl.SSLContext:
    """Raices de certifi mas las del sistema: Windows no siempre tiene todas las publicas."""
    context = ssl.create_default_context(cafile=certifi.where())
    context.load_default_certs()
    return context


class GuardedBackend(httpcore.AsyncNetworkBackend):
    def __init__(self, guard: DestinationGuard):
        self._guard = guard
        self._inner = httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 (firma de httpcore)
        local_address: str | None = None,
        socket_options: Iterable | None = None,
    ) -> httpcore.AsyncNetworkStream:
        last_error: Exception | None = None
        for address in await self._guard.resolve(host, port):
            try:
                return await self._inner.connect_tcp(
                    address, port, timeout, local_address, socket_options
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last_error = exc
        raise last_error or httpcore.ConnectError("sin direcciones")

    async def connect_unix_socket(self, *args, **kwargs) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError("Sockets Unix no permitidos")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class SafeFetcher:
    def __init__(self, settings: Settings, guard: DestinationGuard | None = None):
        self._settings = settings
        guard = guard or DestinationGuard(settings.allowed_ports, settings.allowed_private_hosts)
        transport = httpx.AsyncHTTPTransport()
        # httpx no expone network_backend; se sustituye el pool por uno equivalente y protegido.
        transport._pool = httpcore.AsyncConnectionPool(
            ssl_context=_ssl_context(),
            max_connections=50,
            max_keepalive_connections=10,
            network_backend=GuardedBackend(guard),
        )
        # Sin cookies: nada se comparte entre documentos.
        jar = http.cookiejar.CookieJar(http.cookiejar.DefaultCookiePolicy(allowed_domains=[]))
        self._client = httpx.AsyncClient(
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            cookies=jar,
            timeout=settings.page_timeout_seconds,
            headers={"User-Agent": settings.user_agent},
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def fetch(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        max_bytes: int | None = None,
        on_hop: HopCallback | None = None,
    ) -> FetchResult:
        limit = self._settings.max_document_bytes if max_bytes is None else max_bytes
        original = current = normalize_url(url)
        redirects: list[str] = []
        while True:
            if on_hop:
                await on_hop(current)
            status, resp_headers, body = await self._request(method, current, headers, limit)
            location = resp_headers.get("location")
            if status not in REDIRECT_CODES or not location:
                return FetchResult(original, current, status, resp_headers, body, redirects)
            if len(redirects) >= self._settings.max_redirects:
                raise TooManyRedirectsError("Se supero el limite de redirecciones")
            try:
                current = normalize_url(urljoin(current, location))
            except ValueError as exc:
                raise InvalidURLError("Redireccion malformada") from exc
            redirects.append(current)

    async def _request(
        self, method: str, url: str, headers: dict[str, str] | None, limit: int
    ) -> tuple[int, dict[str, str], bytes]:
        try:
            async with self._client.stream(method, url, headers=headers) as response:
                resp_headers = {k.lower(): v for k, v in response.headers.items()}
                if response.status_code in REDIRECT_CODES and "location" in resp_headers:
                    return response.status_code, resp_headers, b""
                declared = resp_headers.get("content-length", "")
                if method != "HEAD" and declared.isdigit() and int(declared) > limit:
                    raise DocumentTooLargeError(f"El documento supera {limit} bytes")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > limit:
                        raise DocumentTooLargeError(f"El documento supera {limit} bytes")
                return response.status_code, resp_headers, bytes(body)
        except httpx.TimeoutException as exc:
            raise ScrapeTimeoutError("Tiempo de espera agotado al descargar") from exc
        except httpx.InvalidURL as exc:
            raise InvalidURLError("URL rechazada por el cliente HTTP") from exc
        except httpx.HTTPError as exc:
            raise FetchError(f"Error de red: {type(exc).__name__}") from exc
