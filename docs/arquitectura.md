# Arquitectura

Un solo proceso FastAPI. Los archivos son la fuente de verdad; PostgreSQL es un índice opcional.

```text
                 Panel web (/ui)          API REST            scripts/
                        \                    |                   /
                         +---------- servicios (app/services) --+
                                            |
 Internet <- SafeFetcher <- Scraper -> Lightpanda (CDP)   TaskManager (trabajos en segundo plano)
                 |            |
                 |        parsers
                 v            v
           +-----------+  +-----------+  +-----------+
           |  Bronze   |->|  Silver   |->|   Gold    |
           | original  |  |  limpio   |  | contexto, |
           | SHA-256   |  |  bloques  |  | reportes  |
           +-----------+  +-----------+  +-----------+
                 \             |      \         |
                  \            |       +--> Datasets (train / validation / test)
                   \           |
                    +----> PostgreSQL (catálogo, trabajos, trazabilidad)

 Motores Pandas y Polars <- tablas Silver/Gold     Benchmark Engine (procesos aislados)
```

## Paquetes

| Paquete | Responsabilidad | Fase |
|---|---|---|
| `core` | Configuración, errores, seguridad de URL, logs, límite de peticiones, prompt injection | 1, 14 |
| `scraping` | Descarga segura, robots.txt, Lightpanda, reintentos, crawling | 1 |
| `parsers` | HTML a estructura: texto, enlaces, tablas, metadatos, JSON-LD | 1 |
| `medallion` | Capas Bronze, Silver y Gold en archivos; escritura atómica | 2, 3, 10 |
| `preprocessing` | Limpieza, normalización, bloques, calidad, duplicados | 3, 7 |
| `algorithms` | SHA-256, Jaccard, MinHash, SimHash, TF-IDF, BM25, coseno, RRF, fragmentos | 3, 7, 8 |
| `engines` | Contrato común y motores Pandas y Polars | 4 |
| `benchmark` | Generador, procesos aislados, equivalencia, informes | 5 |
| `database` | Modelos, migraciones, repositorios, sincronización | 6 |
| `optimization` | Relevancia, tokens, selección de contexto (MMR, ACO, mochila) | 8, 9 |
| `datasets` | Construcción, división sin contaminación, exportación | 13 |
| `services` | Búsqueda, contexto, analítica, datasets, trabajos | 8–13 |
| `api`, `web` | Rutas REST y panel Jinja2 + HTMX | 11, 12 |

## Flujo de una pregunta

```text
URL -> robots.txt -> descarga validada -> Lightpanda renderiza (red interceptada)
    -> Bronze (bytes originales + DOM) -> limpieza -> bloques -> duplicados -> Silver
    -> fragmentos por sección -> BM25 + TF-IDF -> MMR dentro del presupuesto
    -> contexto con referencias [n] y avisos de prompt injection -> Gold
```

## Decisiones clave

- **Archivos como fuente de verdad** (D10, D28): Bronze direccionado por SHA-256, Silver y Gold en
  JSON, tablas en Parquet. Si PostgreSQL cae no se pierde nada; `scripts.sincronizar` lo reconstruye.
- **El navegador no sale a la red** (D2): Lightpanda solo recibe lo que el motor descarga y valida.
- **Un contrato para los motores** (D18): Pandas y Polars se comparan solo si dan lo mismo.
- **Métodos deterministas primero** (D38): búsqueda y selección sin LLM; los embeddings son opcionales.
- **Un proceso de servidor** (D46): trabajos, caché e índice de duplicados viven en memoria.

Todas las decisiones, con su motivo: [decisiones.md](decisiones.md).
