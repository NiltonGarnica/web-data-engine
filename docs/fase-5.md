# Fase 5 — Benchmark Engine

Fecha: 2026-12-03 (hora local). Unitarias: **238 superadas**. Integración: **15 superadas**.

Datos completos: [tablas](benchmarks/2026-12-03.md) y [JSON](benchmarks/2026-12-03.json).
Equipo: i9-14900KF (32 hilos), 17,0 GB de RAM (4,5 libres), Windows 11, Python 3.14.6, pandas 3.1.2
con tipos Arrow, polars 2.2.0.

## Método

- Cada medición ocurre en un **proceso aislado**, con los motores en orden aleatorio.
- **Caliente**: repeticiones tras 2 de calentamiento (30, 30, 15 y 7 según el tamaño).
- **Fría**: primera ejecución de 3 procesos nuevos. No vacía la caché de disco del sistema.
- Se comparan **todos** los resultados. Un motor distinto pierde su tiempo y se conserva evidencia.
- El resultado siempre se materializa: el modo lazy no gana por no ejecutar.
- **Memoria**: pico del proceso menos base, incluida la carga de los datos.
- Datos sintéticos con semilla 42: 10 % duplicados, 5 % nulos, 10 % de números sucios.

## Resultados con 1.000.000 de registros

Mediana en caliente, en ms. «Veces» es Pandas entre el mejor modo de Polars.

| Operación | Pandas | Mejor Polars | Veces |
|---|---|---|---|
| read_csv | 462,4 | 46,6 (lazy) | 9,9 |
| read_jsonl | 293,4 | 84,3 (lazy) | 3,5 |
| read_parquet | 31,9 | 19,4 (eager) | 1,6 |
| filter | 43,5 | 5,0 (streaming) | 8,8 |
| drop_duplicates | 473,4 | 79,6 (eager) | 6,0 |
| fill_nulls | 7,2 | 4,2 (eager) | 1,7 |
| cast | 50,7 | 4,6 (eager) | 11,0 |
| group_by | 182,9 | 31,2 (eager) | 5,9 |
| sort | 879,7 | 75,8 (eager) | 11,6 |
| join | 109,9 | 16,1 (lazy) | 6,8 |
| normalize | 30,6 | 4,0 (lazy) | 7,6 |
| describe | 77,3 | 8,7 (eager) | 8,8 |
| write_csv | 1391,0 | 40,7 (eager) | 34,2 |
| write_jsonl | 3064,3 | 70,9 (eager) | 43,2 |
| write_parquet | 261,7 | 31,0 (lazy) | 8,4 |
| pipeline_parquet | 116,7 | 11,6 (streaming) | 10,1 |

Elegir el mejor de tres modos favorece ligeramente a Polars; la tabla completa los muestra todos.

## Interpretación

- **Tablas pequeñas**: con 1.000 filas Pandas ganó a los tres modos en `fill_nulls` y `cast`, y a los
  dos modos lazy en `normalize` y `describe`. Son diferencias menores de 1 ms.
- **`read_parquet` con 100.000 filas**: Pandas fue algo más rápido (5,4 frente a 5,6–5,9 ms).
- **Con 1.000.000**, Polars ganó en todo.
- **Eager o lazy**: en operaciones sueltas no hay ventaja general; eager fue más rápido en `sort` y
  `drop_duplicates`. En el flujo completo desde Parquet, lazy tardó 12,8 ms frente a 37,9 y usó
  100 MB frente a 279. Ahí actúan los pushdown.
- **Memoria**: no siempre gana Polars. En `sort`, lazy usó 784 MB frente a 433 de Pandas, y en
  `read_csv`, 309 frente a 190.
- **`write_jsonl`**: el coste de Pandas viene de nuestra decisión de escribir sin perder precisión.
  No representa a `DataFrame.to_json`.
- **Streaming** no mejoró a lazy de forma apreciable: los datos caben en memoria.

## Errores de medición descubiertos

Las dos primeras ejecuciones completas se descartaron.

**Núcleos híbridos.** Tras unos 2 s, Windows pasaba el proceso a los núcleos lentos. `sort` de Pandas:

| Configuración | ms por repetición |
|---|---|
| Sin cambios | 870 → 1.400 desde la quinta |
| Núcleos rápidos fijados | 860–1.010 |
| Núcleos lentos fijados | 1.315–1.445 |
| Sin limitación de energía | 845–935 |

Polars eager no cambió de forma apreciable (unos 80 ms). El sesgo habría dado 16,7 veces en `sort` y
63,5 en `write_csv`, en vez de 11,6 y 34,2. Cada proceso medido desactiva ahora esa limitación.

**CPU.** El contador de Windows avanza cada 15,6 ms y daba valores absurdos. Solo se publica si se
midió al menos 1 s; por eso falta en Polars.

**Incidencia sin explicar.** En la primera ejecución, con poca memoria libre, `write_csv` de Polars lazy
y streaming difirió de Pandas en la columna `score` con 1.000.000 de filas. El ejecutor había borrado
los archivos. No reapareció en 8 ejecuciones directas ni en los 6 benchmarks
posteriores que la incluyeron (2 completos y 4 parciales). La causa es desconocida. Desde entonces se conserva la evidencia.

**Memoria baja.** El p95 de 20 s de `write_jsonl` (Pandas) de la primera ejecución no se repitió. Los
informes marcan ahora el ruido (`~`) y la memoria baja (`!`).

## Limitaciones

- **5.000.000 no se midió**: la estimación pide 8,5 GB libres y había 4,5.
- Un solo equipo, en uso normal, con Docker activo.
- Con 7 repeticiones, el p95 es orientativo.
- Datos sintéticos y columnas cortas; no incluyen textos largos.
- Sin caché de disco fría: vaciarla exige permisos de administrador.
- Pandas con NumPy y DuckDB no se han comparado.
- Los endpoints `/benchmark` corresponden a la fase de API.
