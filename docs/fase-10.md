# Fase 10 — Capa Gold

Fecha: 2026-12-04 (hora local). Unitarias: **303 superadas**. PostgreSQL: **23**.
Las de Lightpanda no se ejecutaron: Docker estaba cerrado y esta fase no toca la extracción.

## Qué contiene

| Elemento | Dónde | Para qué |
|---|---|---|
| Resultado de contexto | `data/gold/results/<id>.json` | Contexto para un LLM, con referencias y tokens por etapa |
| Tablas de la colección | `data/gold/tables/<id>/*.parquet` | Documentos y bloques para Pandas, Polars o DuckDB |
| Reporte | `data/gold/reports/<id>.json` | Dominios, calidad, duplicados, tipos de bloque, avisos |

`POST /optimize-context` guarda en Gold por defecto (`store: false` lo evita) y devuelve `gold_id`.

| Ruta | Función |
|---|---|
| GET /gold | Resultados, más recientes primero |
| GET /gold/{id} | Un resultado completo |
| POST /gold/report | Genera tablas y reporte con Polars |
| GET /gold/report | Último reporte |

## Trazabilidad

```text
Gold.referencias -> Silver (id, bloques) -> Bronze (id, SHA-256) -> bytes originales
```

Una prueba recorre esa cadena: cada bloque citado aparece en el contexto y el SHA-256 del original
se vuelve a calcular.

## PostgreSQL

Migración `0002`: tabla `gold_result_sources` (un resultado puede usar varios documentos) y
`gold_results.silver_document_id` admite nulo. `scripts.sincronizar` también importa Gold.

Para tu base en Docker, con Docker abierto:

```powershell
alembic upgrade head
```

Revertir la 0002 falla si existe algún resultado sin documento principal.

## Prueba real

Reporte de las 17 extracciones de la documentación de PostgreSQL usadas en las Fases 8 y 9:
17 documentos, 15 únicos y 2 duplicados (la misma página extraída dos veces), 1.124 bloques, calidad
media 0,995. Se generó en 17 ms.

## Limitaciones

- El reporte recorre todos los documentos; no es incremental.
- No hay borrado de resultados Gold antiguos.
- «Datasets exportables» se construyen en la Fase 13.
