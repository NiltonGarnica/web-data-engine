# Plan

| Fase | Entregable | Estado |
|---|---|---|
| 0 | Inspección del entorno | Hecho |
| 1 | Extractor con Lightpanda | Hecho |
| 2 | Almacenamiento Bronze | Hecho |
| 3 | Preprocesamiento y Silver | Hecho |
| 4 | Pandas y Polars | Hecho |
| 5 | Benchmark Engine | Hecho (5 M omitido por memoria) |
| 6 | PostgreSQL y migraciones | Hecho |
| 7 | Deduplicación | Hecho |
| 8 | TF-IDF, BM25 y ranking | Hecho |
| 9 | Adaptive Context Optimizer | Hecho (sin mejora real; falta medir con un LLM) |
| 10 | Capa Gold | Siguiente |
| 11 | API REST completa | Pendiente |
| 12 | Dashboard | Pendiente |
| 13 | Dataset Builder | Pendiente |
| 14 | Seguridad y pruebas de carga | Pendiente |
| 15 | Documentación y evaluación final | Pendiente |

Cada fase termina con pruebas superadas, resultados reales documentados y commits.

## Pendiente de autorización

- Recrear Lightpanda con `--block-private-networks` (D3) y `--cdp-max-message-size` (D4).
