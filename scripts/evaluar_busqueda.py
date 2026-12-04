"""Evalua la busqueda con consultas etiquetadas: python -m scripts.evaluar_busqueda --extraer

--extraer descarga primero las paginas de PostgreSQL (solo la primera vez).
"""

import argparse
import asyncio
import json
import math
import statistics
import time
from pathlib import Path

from app.config import get_settings
from app.database.connection import PROJECT
from app.medallion.bronze import BronzeStore
from app.medallion.pipeline import ProcessingPipeline, store_bronze
from app.medallion.silver import SilverStore
from app.optimization.relevance_selector import RelevanceSelector
from app.schemas.silver import CleaningRules
from app.scraping.scraper import Scraper
from app.services.search import current_versions

METHODS = ("tfidf", "bm25", "hybrid")


def matches(passage, page: str, section: str) -> bool:
    if not passage.document.url.endswith(f"/{page}.html"):
        return False
    # "5.11.2" acepta "5.11.2. X" y su subseccion "5.11.2.1. Y", pero no "5.11.20".
    return any(h == section or h.startswith(f"{section}.") for h in passage.chunk.heading_path)


async def fetch(base: str, pages: list[str], root: Path) -> None:
    bronze, silver = BronzeStore(root), SilverStore(root)
    pipeline, scraper = ProcessingPipeline(bronze, silver), Scraper(get_settings())
    try:
        for result in await scraper.scrape_many([f"{base}{p}.html" for p in pages]):
            await store_bronze(bronze, result)
            if result.bronze_id is None:
                raise SystemExit(f"No se pudo extraer {result.url}: {result.error}")
            pipeline.process(result.bronze_id, CleaningRules())
    finally:
        await scraper.close()


def metrics(ranks: list[int | None]) -> dict:
    total = len(ranks)
    found = [r for r in ranks if r is not None]
    return {
        "queries": total,
        "mrr": round(sum(1 / r for r in found) / total, 3),
        **{f"hit@{k}": round(sum(r <= k for r in found) / total, 3) for k in (1, 3, 5)},
        # Con una sola seccion correcta, el nDCG ideal es 1.
        "ndcg@10": round(sum(1 / math.log2(r + 1) for r in found if r <= 10) / total, 3),
    }


def evaluate(documents, queries, strategy: str, limit: int) -> dict:
    start = time.perf_counter()
    selector = RelevanceSelector(documents, strategy, limit)
    index_ms = (time.perf_counter() - start) * 1000
    result = {"strategy": strategy, "limit_words": limit, "chunks": len(selector.passages),
              "index_ms": round(index_ms, 1), "methods": {}}  # fmt: skip
    for method in METHODS:
        ranks, times, groups = [], [], {}
        for q in queries:
            start = time.perf_counter()
            hits, _ = selector.search(q["consulta"], method, 10)
            times.append((time.perf_counter() - start) * 1000)
            place = next(
                (i for i, h in enumerate(hits, 1) if matches(h.passage, q["pagina"], q["seccion"])),
                None,
            )
            ranks.append(place)
            groups.setdefault(q["grupo"], []).append(place)
        result["methods"][method] = {
            "total": metrics(ranks),
            **{name: metrics(values) for name, values in groups.items()},
            "median_ms": round(statistics.median(times), 2),
            "failed": [q["consulta"] for q, r in zip(queries, ranks, strict=True) if r is None],
        }
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extraer", action="store_true")
    parser.add_argument("--data", type=Path, default=PROJECT / "data" / "evaluacion")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    labels = json.loads((PROJECT / "benchmarks/consultas.json").read_text(encoding="utf-8"))
    pages = list(dict.fromkeys(q["pagina"] for q in labels["consultas"]))
    if args.extraer:
        asyncio.run(fetch(labels["base_url"], pages, args.data))
    documents = current_versions(SilverStore(args.data).all())
    present = {d.url.rsplit("/", 1)[1].removesuffix(".html") for d in documents}
    if missing := set(pages) - present:
        raise SystemExit(f"Faltan paginas {sorted(missing)}: usa --extraer")
    results = [
        evaluate(documents, labels["consultas"], strategy, limit)
        for strategy, limit in (("heading", 200), ("heading", 100), ("fixed", 200),
                                ("paragraph", 200))
    ]  # fmt: skip
    text = json.dumps(results, ensure_ascii=False, indent=1)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8", newline="\n")
    print(text)


if __name__ == "__main__":
    main()
