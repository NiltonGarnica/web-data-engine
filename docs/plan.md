# Plan

| Fase | Entregable | Estado |
|---|---|---|
| 0 | Inspección del entorno | Hecho |
| 1 | Extractor con Lightpanda | Hecho |
| 2 | Almacenamiento Bronze | Hecho |
| 3 | Preprocesamiento y Silver | Hecho |
| 4 | Pandas y Polars | Hecho |
| 5 | Benchmark Engine | Hecho (5 M omitido por memoria) |
| 6 | PostgreSQL y migraciones | Hecho (falta crear la base en el servicio de Windows) |
| 7 | Deduplicación | Siguiente |
| 8 | TF-IDF, BM25 y ranking | Pendiente |
| 9 | Adaptive Context Optimizer | Pendiente |
| 10 | Capa Gold | Pendiente |
| 11 | API REST completa | Pendiente |
| 12 | Dashboard | Pendiente |
| 13 | Dataset Builder | Pendiente |
| 14 | Seguridad y pruebas de carga | Pendiente |
| 15 | Documentación y evaluación final | Pendiente |

Cada fase termina con pruebas superadas, resultados reales documentados y commits.

## Pendiente de autorización

- Recrear Lightpanda con `--block-private-networks` (D3) y `--cdp-max-message-size` (D4).
- Crear el usuario y la base en el PostgreSQL 16 de Windows (ver README).
