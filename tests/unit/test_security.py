import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core.exceptions import DNSError, InvalidURLError, UnsafeDestinationError
from app.core.logging import redact
from app.core.security import DestinationGuard, is_public_ip, normalize_url


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("HTTPS://Example.COM:443", "https://example.com/"),
        ("http://example.com:8080/a?b=1#c", "http://example.com:8080/a?b=1"),
        ("https://españa.es/", "https://xn--espaa-rta.es/"),
        ("http://[::1]/", "http://[::1]/"),
    ],
)
def test_urls_validas(raw, expected):
    assert normalize_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["", "example.com", "ftp://a.com", "file:///etc/passwd", "http://", "http://u:p@a.com",
     "http://a.com:99999", "http://a b.com", "http://a.com\\@b.com", "javascript:alert(1)",
     "http://a.com/\nx", "http://[::1", "http://" + "a" * 3000],
)  # fmt: skip
def test_urls_invalidas(raw):
    with pytest.raises(InvalidURLError):
        normalize_url(raw)


@given(st.text(max_size=60))
def test_normalizar_nunca_falla_de_forma_inesperada(text):
    for raw in (text, "http://" + text):
        try:
            result = normalize_url(raw)
        except InvalidURLError:
            continue
        assert normalize_url(result) == result


@pytest.mark.parametrize(
    "ip",
    ["127.0.0.1", "10.0.0.1", "172.17.0.1", "192.168.1.1", "169.254.169.254", "0.0.0.0",
     "100.64.0.1", "224.0.0.1", "::1", "fe80::1%eth0", "fc00::1", "::ffff:127.0.0.1",
     "64:ff9b::7f00:1", "2002:7f00:1::", "::127.0.0.1", "no-ip"],
)  # fmt: skip
def test_ips_no_publicas(ip):
    assert not is_public_ip(ip)


@pytest.mark.parametrize("ip", ["1.1.1.1", "2606:4700:4700::1111"])
def test_ips_publicas(ip):
    assert is_public_ip(ip)


class FakeGuard(DestinationGuard):
    addresses: list[str] = []

    async def _lookup(self, host, port):
        return self.addresses


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "2130706433", "0x7f.1"])
async def test_guard_bloquea_loopback(host):
    with pytest.raises((UnsafeDestinationError, DNSError)):
        await DestinationGuard({80}).resolve(host, 80)


async def test_guard_rechaza_si_una_ip_es_privada():
    guard = FakeGuard({80})
    guard.addresses = ["1.1.1.1", "10.0.0.1"]
    with pytest.raises(UnsafeDestinationError):
        await guard.resolve("mixto.example", 80)


async def test_guard_rechaza_puertos():
    guard = FakeGuard({80})
    guard.addresses = ["1.1.1.1"]
    with pytest.raises(UnsafeDestinationError):
        await guard.resolve("a.example", 5432)


async def test_excepcion_no_se_extiende_a_otro_puerto():
    guard = DestinationGuard({80}, {"127.0.0.1:9000"})
    assert await guard.resolve("127.0.0.1", 9000) == ["127.0.0.1"]
    with pytest.raises(UnsafeDestinationError):
        await guard.resolve("127.0.0.1", 80)


def test_redaccion():
    assert "secreto" not in redact("GET https://u:secreto@a.com/x?token=secreto fin")
