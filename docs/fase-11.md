# Fase 11 — API REST completa

Fecha: 2026-12-04 (hora local). Unitarias: **309 superadas**. PostgreSQL: **24**.

Todos los endpoints de la especificación existen, salvo los de datasets (Fase 13). En total hay 26
operaciones, documentadas en <http://localhost:8000/docs>.

## Nuevo

| Ruta | Función |
|---|---|
| POST /benchmark | Inicia un benchmark en segundo plano (202). Solo uno a la vez (409); máximo 1 M registros |
| GET /benchmark/results | Informes, más recientes primero |
| GET /benchmark/results/{id} | Informe completo |
| GET /analytics | Documentos, dominios, duplicados, calidad, estados HTTP, tiempos y, con base de datos, errores de extracción |
| GET /tasks/{id} | Estado, progreso y resultado de un trabajo en segundo plano |

`/scrape/batch`, `/crawl` y `/process/batch` aceptan `?background=true`: responden 202 con la cabecera
`Location: /tasks/{id}`.

## Cómo se evita bloquear el servidor

- Trabajo de CPU o disco: en hilos (`asyncio.to_thread`).
- Benchmarks: procesos aislados (Fase 5).
- Operaciones largas: trabajos en segundo plano; como máximo 2 a la vez.

Una prueba lanza un benchmark y comprueba que `/health` responde en menos de 1 s mientras corre.

## Errores

Siempre `{"error": {"code", "message"}}`: 404 no existe, 409 ocupado, 422 datos no válidos,
502 extracción fallida, 503 sin base de datos o sin modelo de embeddings. Un fallo inesperado de un
trabajo se resume en `internal_error` sin exponer el detalle.

## Limitaciones

- Los trabajos viven en memoria: se pierden al reiniciar y se conservan los 200 últimos.
- Un solo proceso de servidor (también lo exige la deduplicación de la Fase 7).
- Sin autenticación ni límite de peticiones: la API es solo local. Lo trata la Fase 14.
