"""Datos sinteticos reproducibles, con la forma de registros extraidos de la web."""

import json
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pa_csv
import pyarrow.parquet as pq

from app.schemas.engines import Schema

SCHEMA: Schema = {
    "id": "integer",
    "domain": "string",
    "language": "string",
    "url": "string",
    "words": "integer",
    "score": "float",
    "valid": "boolean",
    "published": "date",
    "raw_number": "string",
}
DOMAIN_SCHEMA: Schema = {"domain": "string", "category": "string", "weight": "float"}
DOMAINS = 500
DUPLICATE_RATIO = 0.1
NULL_RATIO = 0.05
CHUNK = 250_000
VERSION = 1


def _with_nulls(rng: np.random.Generator, values: np.ndarray, kind: pa.DataType) -> pa.Array:
    return pa.array(values, type=kind, mask=rng.random(len(values)) < NULL_RATIO)


def build_table(rows: int, seed: int) -> pa.Table:
    """El 10 % final repite filas anteriores; luego se mezcla todo."""
    rng = np.random.default_rng([seed, rows])
    unique = rows - int(rows * DUPLICATE_RATIO)
    domain = np.minimum(rng.zipf(1.3, unique), DOMAINS) - 1
    names = pa.array([f"sitio{i}.example" for i in range(DOMAINS)])
    domains = names.take(pa.array(domain))
    ids = pa.array(np.arange(unique, dtype=np.int64))
    urls = pc.binary_join_element_wise("https://", domains, "/p/", ids.cast(pa.string()), "")
    languages = np.array(["es", "en", "fr", "pt"])[rng.integers(0, 4, unique)]
    days = rng.integers(18_000, 20_000, unique).astype("datetime64[D]")
    numbers = pa.array(rng.integers(0, 10_000, unique)).cast(pa.string())
    dirty = pa.array(rng.random(unique) < 0.1)
    table = pa.table(
        {
            "id": ids,
            "domain": domains,
            "language": _with_nulls(rng, languages, pa.string()),
            "url": urls,
            "words": _with_nulls(rng, rng.poisson(300, unique).astype(np.int64), pa.int64()),
            "score": _with_nulls(rng, np.round(rng.random(unique), 6), pa.float64()),
            "valid": pa.array(rng.random(unique) < 0.9),
            "published": pa.array(days, type=pa.date32()),
            "raw_number": pc.if_else(dirty, "no disponible", numbers),
        }
    )
    extra = rng.integers(0, unique, rows - unique)
    order = rng.permutation(np.concatenate([np.arange(unique), extra]))
    return table.take(pa.array(order)).combine_chunks()


def generate(rows: int, seed: int, root: Path) -> Path:
    """Crea los archivos una sola vez por tamano y semilla."""
    folder = root / f"v{VERSION}-{rows}-{seed}"
    marker = folder / "ready.json"
    if marker.exists():
        return folder
    folder.mkdir(parents=True, exist_ok=True)
    table = build_table(rows, seed)
    pq.write_table(table, folder / "data.parquet", row_group_size=100_000)
    pa_csv.write_csv(table, folder / "data.csv")
    with (folder / "data.jsonl").open("w", encoding="utf-8", newline="\n") as file:
        for batch in table.to_batches(max_chunksize=CHUNK):
            for row in batch.to_pylist():
                row["published"] = row["published"].isoformat()
                file.write(json.dumps(row) + "\n")
    rng = np.random.default_rng(seed)
    dimension = pa.table(
        {
            "domain": [f"sitio{i}.example" for i in range(DOMAINS)],
            "category": [f"categoria{i % 12}" for i in range(DOMAINS)],
            "weight": np.round(rng.random(DOMAINS), 6),
        }
    )
    pq.write_table(dimension, folder / "domains.parquet")
    marker.write_text(json.dumps({"rows": rows, "seed": seed, "version": VERSION}))
    return folder
