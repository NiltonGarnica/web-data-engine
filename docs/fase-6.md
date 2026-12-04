# Fase 6 — PostgreSQL y migraciones

Fecha: 2026-12-03 (hora local). Unitarias: **243 superadas**. PostgreSQL 16: **22 superadas**.
Integración con Lightpanda: **16 superadas**.

Las pruebas usaron un PostgreSQL 16 temporal y aislado. La base del servicio de Windows **no se ha
creado todavía**: requiere la contraseña de quien administra el equipo (ver README).

## Diseño

```text
archivos (fuente de verdad) --> Catalog --> PostgreSQL (índice consultable)
            \____________ scripts.sincronizar ____________/
```

- Los originales no entran en PostgreSQL: se guarda su ruta y su SHA-256.
- Si PostgreSQL cae, la extracción y el procesamiento terminan en disco, avisan con
  `database_error` y se recuperan con `python -m scripts.sincronizar`, que es repetible.
- Sin `DATABASE_URL`, todo funciona solo con archivos.
- Con ella, los listados salen de la base y los trabajos fallidos también quedan registrados.

## Tablas

```text
sources 1--N scraping_jobs 1--N bronze_documents 1--N silver_documents 1--N document_chunks
                                                          |--N gold_results
                                                          |--N dataset_records N--1 datasets
benchmark_runs
```

`gold_results`, `datasets` y `dataset_records` existen, pero se usarán en sus fases.
Se añadieron a las entidades pedidas los campos que exige la trazabilidad: `source_id`,
`error_code`, `text_hash`, `duplicate_of`, `status`, `report_id`, etc.

| Índice | Uso |
|---|---|
| B-Tree | Claves, fechas, hashes, calidad, estado |
| GIN `jsonb_path_ops` | Búsquedas dentro de `metadata` en documentos y bloques |
| Hash | `final_url`: una URL larga no cabe en un B-Tree |

Restricciones: estados válidos, calidad entre 0 y 1, SHA-256 bien formado, un duplicado apunta a
otro documento y no a sí mismo, y un documento usado en un dataset no se puede borrar.

## Verificación

- Migración aplicada, revertida y reaplicada; `alembic check` sin diferencias.
- Datos reales sincronizados dos veces con el mismo resultado: 8 Bronze, 9 Silver, 780 bloques y
  1.064 mediciones de benchmark.
- API real: extracción, trabajo, procesamiento y listados correctos.
- 40 registros simultáneos crean un solo origen.
- Pruebas con PostgreSQL caído, registros dañados, caracteres NUL y contraseñas en errores.

## Defectos corregidos

- La actualización de filas usaba `meta` en lugar de la columna `metadata` y fallaba.
- Una prueba nueva intentó conectarse por error al PostgreSQL del equipo con un usuario ficticio y
  fue rechazada. Ahora no abre conexiones y las pruebas ignoran el `.env`.

## Limitaciones

- `token_count` queda nulo hasta la fase de tokens.
- `/jobs/{id}` consulta trabajos ya terminados; la ejecución en segundo plano es de la fase de API.
- Una URL final de más de 2.048 caracteres no se indexa (aviso `database_error`).
- El índice de duplicados sigue en memoria: un solo proceso de servidor.
