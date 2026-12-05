"""Prueba de carga de la API con datos ya procesados (no extrae paginas: no carga sitios ajenos).

1. Arranca el servidor con RATE_LIMIT_ENABLED=false (si no, el limite corta la prueba).
2. locust -f benchmarks/locustfile.py --host http://127.0.0.1:8000 --headless -u 20 -r 5 -t 60s
"""

import json
import random
from pathlib import Path

from locust import HttpUser, between, task

QUERIES = [
    q["consulta"]
    for q in json.loads((Path(__file__).parent / "consultas.json").read_text("utf-8"))["consultas"]
]


class Reader(HttpUser):
    """Uso tipico: consultar y buscar mucho, construir contexto de vez en cuando.

    Ninguna tarea puede llamarse `context`: Locust usa ese metodo para registrar cada peticion.
    """

    wait_time = between(0.2, 1.0)

    @task(5)
    def buscar(self):
        self.client.post("/search", json={"query": random.choice(QUERIES), "top_k": 5},
                         name="/search")  # fmt: skip

    @task(2)
    def construir_contexto(self):
        body = {"query": random.choice(QUERIES), "budget_tokens": 800, "store": False}
        self.client.post("/optimize-context", json=body, name="/optimize-context")

    @task(2)
    def listar(self):
        self.client.get("/silver?limit=20", name="/silver")

    @task(1)
    def analitica(self):
        self.client.get("/analytics", name="/analytics")

    @task(1)
    def salud(self):
        self.client.get("/health", name="/health")
