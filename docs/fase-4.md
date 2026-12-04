# Fase 4 — Pandas y Polars

Fecha: 2026-12-03. Unitarias: **208 superadas**. Integración: **15 superadas**.
Versiones: pandas 3.1.2, polars 2.2.0, pyarrow 26.0.1.

## Diseño

`DataEngine` valida cada operación y define el significado; cada motor solo la ejecuta.
Se prueban cuatro modos: Pandas, Polars eager, Polars lazy y Polars lazy con streaming.

Los parsers convierten HTML; los motores reciben registros (`silver_records.py`).

| Operación | Contrato |
|---|---|
| Lectura CSV, JSON, JSONL | Esquema obligatorio |
| Nulos | NaN es nulo, −0.0 es 0.0 y, en CSV, la cadena vacía es nula |
| Filtros | Comparar con nulo excluye la fila |
| Duplicados | Conserva el primero y el orden |
| Orden | Estable, nulos al final |
| Agrupación | El nulo es un grupo; salida ordenada por clave |
| Join | Nulo no coincide con nulo; conserva el orden izquierdo |
| Conversión | Lo inválido queda nulo; nunca se truncan decimales |
| Normalización | Columna constante da 0 |

## Diferencias halladas entre motores

| Caso | Pandas / Arrow | Polars | Contrato |
|---|---|---|---|
| Texto `2024-02-30` a fecha | 1 de marzo | nulo | nulo |
| `sum` de textos | los concatena | no probado | error |
| Join con clave nula | coinciden | no coinciden | no coinciden |
| Conteo de únicos con nulos | no cuenta el nulo | lo cuenta | no lo cuenta |
| Nulos al ordenar | al final | al principio | al final |
| 0.0 y −0.0 al ordenar por varias columnas | error | funciona | se unifican |
| Entero mayor de 2⁵³ a decimal | error | pierde precisión | pierde precisión |
| Datos inválidos en lectura lazy | — | falla al ejecutar | error controlado |

## Verificación

- Pruebas cruzadas: mismo orden, columnas, tipos y valores (tolerancia 1e-9 en decimales).
- Hypothesis genera tablas aleatorias y compara los cuatro modos.
- Mutaciones: 7 cambios que rompen el contrato. Se detectaron 6; la de −0.0 sobrevivió y por eso
  se añadió una prueba específica.
- Datos reales: 9 documentos Silver y 23 grupos (filtro, join, agrupación y estadísticas): los
  cuatro modos equivalentes.

Plan lazy real (`python -m scripts.comparar_motores`):

```text
NDJson SCAN blocks.jsonl      PROJECT 4/7 COLUMNS   SELECTION: col("words") >= 3
Parquet SCAN documents.parquet PROJECT 3/12 COLUMNS
```

El filtro y la selección se aplican **al leer**: predicate y projection pushdown. Polars usó 32 hilos.

## Limitaciones

- Todavía no hay tiempos: la comparación de velocidad es la Fase 5.
- Pandas usa tipos Arrow, no NumPy; los resultados de rendimiento se referirán a esa variante.
- Escribir JSON desde Pandas pasa por Python para no perder precisión: será lento.
- El JSON (no JSONL) se carga entero en memoria en ambos motores.
- Las fechas con hora no admiten zona horaria.
