"""Tablas Markdown a partir de un informe. No calcula nada que no se haya medido."""

from app.schemas.benchmark import BenchmarkReport, BenchmarkResult

NOISY_CV = 0.2
LOW_MEMORY_BYTES = 2_000_000_000


def _marks(result: BenchmarkResult, cv: float) -> str:
    marks = "~" if cv > NOISY_CV else ""
    if (result.min_available_bytes or LOW_MEMORY_BYTES) < LOW_MEMORY_BYTES:
        marks += "!"
    return marks


def _cell(result: BenchmarkResult | None, field: str) -> str:
    if result is None:
        return "—"
    if result.status != "ok":
        return result.status
    if field == "warm" and result.warm:
        return f"{result.warm.median_ms:.2f} (p95 {result.warm.p95_ms:.2f})" + _marks(
            result, result.warm.cv
        )
    if field == "cold" and result.cold:
        return f"{result.cold.median_ms:.1f}" + _marks(result, result.cold.cv)
    if field == "memory" and result.peak_rss_bytes and result.baseline_rss_bytes:
        return f"{(result.peak_rss_bytes - result.baseline_rss_bytes) / 1e6:.0f}"
    if field == "cpu" and result.cpu_cores is not None:
        return f"{result.cpu_cores:.1f}"
    return "—"


def table(report: BenchmarkReport, size: int, field: str) -> str:
    engines = report.config.engines
    by_key = {(r.operation, r.engine): r for r in report.results if r.size == size}
    operations = list(dict.fromkeys(r.operation for r in report.results if r.size == size))
    lines = ["| Operación | " + " | ".join(engines) + " |", "|---|" + "---|" * len(engines)]
    for name in operations:
        cells = [_cell(by_key.get((name, e)), field) for e in engines]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def render(report: BenchmarkReport) -> str:
    env = report.environment
    parts = [
        f"# Benchmark {report.id}",
        f"{report.started_at:%Y-%m-%d %H:%M} UTC · Python {env.python} · {env.platform} · "
        f"{env.cpu_logical} hilos · {env.memory_total_bytes / 1e9:.1f} GB "
        f"({env.memory_available_bytes / 1e9:.1f} libres al empezar) · "
        + ", ".join(f"{k} {v}" for k, v in env.versions.items()),
    ]
    titles = {
        "warm": "Tiempo en caliente: mediana (p95), ms",
        "cold": "Primera ejecución de un proceso nuevo: mediana, ms",
        "memory": "Memoria: pico menos base del proceso, MB",
        "cpu": "Núcleos usados de media",
    }
    parts.append(
        "`~`: coeficiente de variación mayor de 0,2. `!`: hubo menos de 2 GB libres. "
        "`—`: no medible con fiabilidad. Memoria: pico del proceso, incluida la carga de datos."
    )
    for size in sorted({r.size for r in report.results}):
        parts.append(f"## {size:,} registros".replace(",", "."))
        if all(r.status == "skipped" for r in report.results if r.size == size):
            parts.append("Omitido: memoria libre insuficiente.")
            continue
        for field, title in titles.items():
            parts += [f"### {title}", table(report, size, field)]
    return "\n\n".join(parts) + "\n"
