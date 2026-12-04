"""Comprueba que los motores dan lo mismo con los documentos Silver guardados.

Uso: python -m scripts.comparar_motores. No mide tiempos: eso es la Fase 5.
"""

import tempfile
from pathlib import Path

from app.config import get_settings
from app.engines.engine_interface import DataEngine
from app.engines.equivalence import differences
from app.engines.pandas_engine import PandasEngine
from app.engines.polars_engine import PolarsEngine
from app.engines.silver_records import (
    BLOCK_SCHEMA,
    DOCUMENT_SCHEMA,
    block_records,
    document_records,
)
from app.medallion.silver import SilverStore
from app.schemas.engines import Aggregation, Condition


def analyse(engine: DataEngine, folder: Path) -> tuple[object, list[dict], list[dict]]:
    documents = engine.read(folder / "documents.parquet", "parquet", DOCUMENT_SCHEMA)
    blocks = engine.read(folder / "blocks.jsonl", "jsonl", BLOCK_SCHEMA)
    blocks = engine.filter(blocks, [Condition(column="words", op="ge", value=3)])
    joined = engine.join(blocks, documents, on=["silver_id"])
    summary = engine.group_by(
        joined,
        ["domain", "kind"],
        [
            Aggregation(column="position", function="count", alias="bloques"),
            Aggregation(column="words", function="sum", alias="palabras"),
            Aggregation(column="words", function="median", alias="mediana"),
            Aggregation(column="quality", function="mean", alias="calidad"),
        ],
    )
    stats = [s.model_dump() for s in engine.describe(blocks, ["chars", "words"])]
    return summary, engine.to_records(summary), stats


def main() -> int:
    documents = SilverStore(get_settings().data_directory).all()
    if not documents:
        print("No hay documentos Silver. Extrae y procesa alguno primero.")
        return 1
    pandas, lazy = PandasEngine(), PolarsEngine(lazy=True)
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        frame = pandas.from_records(document_records(documents), DOCUMENT_SCHEMA)
        pandas.write(frame, folder / "documents.parquet", "parquet")
        frame = pandas.from_records(block_records(documents), BLOCK_SCHEMA)
        pandas.write(frame, folder / "blocks.jsonl", "jsonl")
        _, expected, expected_stats = analyse(pandas, folder)
        print(f"{len(documents)} documentos, {len(expected)} grupos")
        failed = False
        for engine in (PolarsEngine(), lazy, PolarsEngine(lazy=True, streaming=True)):
            frame, records, stats = analyse(engine, folder)
            found = differences(expected, records) + differences(expected_stats, stats)
            failed |= bool(found)
            print(engine.name, "streaming" if engine.streaming else "", found or "equivalente")
            if engine is lazy:
                print(lazy.explain(frame))
    print("hilos de Polars:", PolarsEngine.threads())
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
