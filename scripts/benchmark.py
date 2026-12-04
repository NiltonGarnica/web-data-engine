"""Ejecuta benchmarks: python -m scripts.benchmark --sizes 1000 10000 [--operations sort join]"""

import argparse
from pathlib import Path

from app.benchmark.report import render
from app.benchmark.runner import run_benchmark
from app.config import get_settings
from app.schemas.benchmark import BenchmarkConfig


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[1_000, 10_000, 100_000])
    parser.add_argument("--operations", nargs="+")
    parser.add_argument("--engines", nargs="+")
    parser.add_argument("--repetitions", type=int)
    parser.add_argument("--cold-processes", type=int, default=3)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--markdown", type=Path, help="Guardar tambien las tablas")
    args = vars(parser.parse_args())
    markdown = args.pop("markdown")
    config = BenchmarkConfig(**{k: v for k, v in args.items() if v is not None})
    root = get_settings().data_directory / "benchmarks"
    report = run_benchmark(config, root, lambda text: print(text, flush=True))
    if markdown:
        markdown.write_text(render(report), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
