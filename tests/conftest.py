import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

# Las pruebas nunca usan la base de datos del .env del usuario.
os.environ["DATABASE_URL"] = ""
# Las pruebas hacen muchas peticiones seguidas; las del limite lo activan a mano.
os.environ["RATE_LIMIT_ENABLED"] = "false"

from app.config import Settings

FIXTURES = Path(__file__).parent / "fixtures"


class Site:
    """Servidor HTTP local. routes: ruta -> (estado, cabeceras, cuerpo) o funcion."""

    def __init__(self):
        self.routes = {}
        self.hits = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                site.hits.append(self.path)
                route = site.routes.get(self.path.split("?")[0], (404, {}, b"no"))
                status, headers, body = route() if callable(route) else route
                self.send_response(status)
                for key, value in {"Content-Type": "text/html; charset=utf-8", **headers}.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.host = f"127.0.0.1:{self.port}"
        self.url = f"http://{self.host}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def html(self, path, body, status=200, **headers):
        data = body.encode() if isinstance(body, str) else body
        self.routes[path] = (status, headers, data)

    def slow(self, path, seconds):
        def respond():
            time.sleep(seconds)
            return 200, {}, b"<p>tarde</p>"

        self.routes[path] = respond


@pytest.fixture
def site():
    value = Site()
    yield value
    value.server.shutdown()
    value.server.server_close()


@pytest.fixture
def settings(site):
    return Settings(
        _env_file=None,
        allowed_private_hosts={site.host},
        min_host_interval_seconds=0,
        retry_base_delay_seconds=0.01,
        page_timeout_seconds=5,
    )


@pytest.fixture
def article():
    return (FIXTURES / "articulo.html").read_text(encoding="utf-8")
