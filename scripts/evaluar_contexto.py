"""Compara selectores de contexto con las consultas etiquetadas de benchmarks/consultas.json.

python -m scripts.evaluar_contexto --data CARPETA (la misma de scripts.evaluar_busqueda)
"""

import argparse
import itertools
import json
import statistics
import time
from pathlib import Path

from app.database.connection import PROJECT
from app.medallion.bronze import BronzeStore
from app.medallion.silver import SilverStore
from app.optimization.context_optimizer import DEFAULT_WEIGHTS, Weights, overlap
from app.schemas.context import ContextRequest
from app.services.context import ContextService
from app.services.search import SearchService, current_versions

METHODS = ("first", "relevance", "mmr", "knapsack", "aco")
BUDGETS = (200, 400, 800)


def correct(passage, query) -> bool:
    if not passage.document.url.endswith(f"/{query['pagina']}.html"):
        return False
    section = query["seccion"]
    return any(h == section or h.startswith(f"{section}.") or h.startswith(f"{section} ")
               for h in passage.chunk.heading_path)  # fmt: skip


def run(service, documents, queries, method, budget, weights=DEFAULT_WEIGHTS) -> dict:
    found, share, redundancy, used, times = [], [], [], [], []
    for query in queries:
        scope = documents
        if documents is None:  # solo la pagina de la respuesta
            scope = [d for d in ALL if d.url.endswith(f"/{query['pagina']}.html")]
        request = ContextRequest(query=query["consulta"], budget_tokens=budget, method=method)
        start = time.perf_counter()
        selector, chosen, _ = service.choose(request, scope, weights)
        times.append((time.perf_counter() - start) * 1000)
        hits = [correct(selector.passages[c.position], query) for c in chosen]
        tokens = sum(c.tokens for c in chosen)
        found.append(any(hits))
        share.append(sum(c.tokens for c, h in zip(chosen, hits, strict=True) if h) / tokens
                     if tokens else 0.0)  # fmt: skip
        pairs = list(itertools.combinations(chosen, 2))
        redundancy.append(statistics.fmean(overlap(a, b) for a, b in pairs) if pairs else 0.0)
        used.append(tokens / budget)
    return {
        "covered": round(statistics.fmean(found), 3),
        "answer_share": round(statistics.fmean(share), 3),
        "redundancy": round(statistics.fmean(redundancy), 3),
        "budget_used": round(statistics.fmean(used), 3),
        "median_ms": round(statistics.median(times), 2),
    }


def main() -> None:
    global ALL
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=PROJECT / "data" / "evaluacion")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    queries = json.loads((PROJECT / "benchmarks/consultas.json").read_text(encoding="utf-8"))
    queries = queries["consultas"]
    silver = SilverStore(args.data)
    ALL = current_versions(silver.all())
    service = ContextService(SearchService(silver), BronzeStore(args.data))
    count = service.counter.count
    pages = {q["pagina"] for q in queries}
    full = [count(d.cleaned_text) for d in ALL if d.url.rsplit("/", 1)[1][:-5] in pages]
    report = {
        "token_counter": service.counter.name,
        "page_tokens": {"median": statistics.median(full), "max": max(full)},
        "results": {},
        "sensitivity": {},
    }
    for scope, documents in (("pagina", None), ("coleccion", ALL)):
        for budget in BUDGETS:
            for method in METHODS:
                key = f"{scope}/{budget}/{method}"
                report["results"][key] = run(service, documents, queries, method, budget)
                print(key, report["results"][key], flush=True)
    # Sensibilidad a los pesos: informativa, los valores por defecto no se cambian con ella.
    for redundancy, quality in itertools.product((0.0, 0.25, 0.5, 1.0), (0.0, 0.1, 0.3)):
        weights = Weights(relevance=0.7, quality=quality, density=0.1, redundancy=redundancy)
        key = f"delta={redundancy}/beta={quality}"
        report["sensitivity"][key] = run(service, ALL, queries, "aco", 400, weights)
        print(key, report["sensitivity"][key], flush=True)
    if args.output:
        args.output.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")


ALL: list = []

if __name__ == "__main__":
    main()
