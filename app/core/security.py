"""Validacion de URLs y destinos de red (proteccion SSRF)."""

import asyncio
import ipaddress
import re
import socket
from collections.abc import Iterable
from urllib.parse import SplitResult, urlsplit, urlunsplit

from app.core.exceptions import DNSError, InvalidURLError, UnsafeDestinationError

MAX_URL_LENGTH = 2048
# IDNA puede producir caracteres no validos para un host (hallado con Hypothesis).
_HOST = re.compile(r"[a-z0-9_-]+(\.[a-z0-9_-]+)*")
DEFAULT_PORTS = {"http": 80, "https": 443}
# Prefijos que incrustan IPv4: podrian traducirse a una direccion interna.
_EMBEDDING_NETWORKS = [
    ipaddress.ip_network(n)
    for n in ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "2001::/32", "::/96")
]


def is_public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return is_public_ip(str(ip.ipv4_mapped))
        if any(ip in network for network in _EMBEDDING_NETWORKS):
            return False
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def normalize_url(url: str) -> str:
    """Valida la sintaxis y devuelve la URL canonica, sin fragmento."""
    url = url.strip()
    if not url or len(url) > MAX_URL_LENGTH or "\\" in url:
        raise InvalidURLError("URL vacia, demasiado larga o con caracteres no permitidos")
    if any(ord(c) < 33 or ord(c) == 127 for c in url):
        raise InvalidURLError("La URL contiene espacios o caracteres de control")
    try:
        parts = urlsplit(url)
        port = parts.port
        host = parts.hostname
    except ValueError as exc:
        raise InvalidURLError("URL malformada") from exc
    if parts.scheme not in DEFAULT_PORTS:
        raise InvalidURLError("Solo se admiten URLs http y https")
    if not host:
        raise InvalidURLError("La URL no tiene host")
    if "@" in parts.netloc:
        raise InvalidURLError("No se admiten credenciales en la URL")
    if ":" not in host:
        try:
            host = host.encode("idna").decode("ascii").lower().rstrip(".")
        except UnicodeError as exc:
            raise InvalidURLError("Host no valido") from exc
        if not _HOST.fullmatch(host):
            raise InvalidURLError("Host no valido")
    netloc = f"[{host}]" if ":" in host else host
    if port is not None and port != DEFAULT_PORTS[parts.scheme]:
        netloc += f":{port}"
    return urlunsplit(SplitResult(parts.scheme, netloc, parts.path or "/", parts.query, ""))


class DestinationGuard:
    """Decide si se puede abrir una conexion a host:puerto y con que IPs."""

    def __init__(self, allowed_ports: Iterable[int], allowed_private_hosts: Iterable[str] = ()):
        self._ports = set(allowed_ports)
        self._exceptions = {h.lower() for h in allowed_private_hosts}

    async def _lookup(self, host: str, port: int) -> list[str]:
        loop = asyncio.get_running_loop()
        try:
            infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError) as exc:
            raise DNSError(f"No se pudo resolver el host {host}") from exc
        return list(dict.fromkeys(str(info[4][0]) for info in infos))

    async def resolve(self, host: str, port: int) -> list[str]:
        """Devuelve IPs verificadas. Si alguna es privada se rechaza el host completo."""
        host = host.lower()
        excepted = f"{host}:{port}" in self._exceptions
        if not excepted and port not in self._ports:
            raise UnsafeDestinationError(f"Puerto no permitido: {port}")
        addresses = await self._lookup(host, port)
        if not addresses:
            raise DNSError(f"El host {host} no tiene direcciones")
        if not excepted and not all(is_public_ip(a) for a in addresses):
            raise UnsafeDestinationError("El destino resuelve a una red no publica")
        return addresses
