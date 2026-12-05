# Web Data Engine

Motor de extracción y procesamiento de información web para sistemas de IA: extrae páginas con
Lightpanda, conserva el original, lo limpia, detecta duplicados, busca lo relevante para una
pregunta y prepara contexto reducido y datasets trazables.

**Versión 1.0.0: las 16 fases están terminadas.** Qué se cumplió, qué no y qué falta:
[evaluación final](docs/evaluacion-final.md).

```text
URL -> Lightpanda -> Bronze (original) -> Silver (limpio) -> búsqueda -> Gold (contexto) -> datasets
```

## Requisitos

- Python 3.12 o superior y Docker.
- Lightpanda en `ws://localhost:9222`. Si ya tienes el contenedor: `docker start lightpanda`.
  En un equipo nuevo:

  ```powershell
  docker run -d --name lightpanda -p 127.0.0.1:9222:9222 lightpanda/browser:nightly
  ```

## Instalación

Clona en una ruta corta: con rutas muy largas, pip falla en Windows.

```powershell
git clone URL_DEL_REPOSITORIO
cd web-data-engine
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
```

No hace falta `playwright install`: solo se usa como cliente CDP.

## Base de datos (opcional)

Sin ella, el motor trabaja solo con archivos. Con Docker se usa un PostgreSQL propio en el puerto
5433, que no toca ningún PostgreSQL ya instalado. Desde la carpeta del proyecto:

1. Crea `.env` con una contraseña aleatoria (si ya tienes `.env`, añade a mano las dos líneas
   `POSTGRES_PASSWORD` y `DATABASE_URL`):

   ```powershell
   python scripts/preparar_env.py
   ```

2. Arranca PostgreSQL:

   ```powershell
   docker compose up -d --wait
   ```

3. Crea las tablas e importa lo que ya tengas en archivos:

   ```powershell
   alembic upgrade head
   ```

   ```powershell
   python -m scripts.sincronizar
   ```

No borres `.env`: la contraseña queda fijada al crear la base. Para usar otro PostgreSQL basta con
cambiar `DATABASE_URL`. En otra computadora se repiten los pasos: mismas tablas, datos independientes.

## Uso

```powershell
uvicorn app.main:app --reload --loop asyncio:ProactorEventLoop
```

En Windows `--loop` es obligatorio junto a `--reload` (decisión D5).

- Panel: <http://localhost:8000/ui>
- Documentación interactiva de la API: <http://localhost:8000/docs>

| Método | Ruta | Función |
|---|---|---|
| GET | /health | Estado del servicio |
| GET | /health/browser | Abre una página CDP real |
| GET | /health/database | Conexión y migraciones |
| GET | /jobs/{id} | Trabajo registrado (necesita base de datos) |
| POST | /scrape | Extraer una URL |
| POST | /scrape/batch | Extraer hasta 50 URLs |
| POST | /crawl | Recorrer enlaces del mismo host |
| GET | /bronze | Listar documentos guardados |
| GET | /bronze/{id} | Registro original |
| GET | /bronze/{id}/content | Descargar contenido (`variant=raw` o `rendered`) |
| GET | /documents/{id} | Documento estructurado |
| POST | /process/{id} | Limpiar un documento Bronze (reglas opcionales) |
| POST | /process/batch | Limpiar varios |
| GET | /silver | Listar documentos limpios |
| GET | /silver/{id} | Documento limpio |
| POST | /search | Fragmentos relevantes para una consulta |
| POST | /optimize-context | Contexto reducido para un LLM, dentro de un presupuesto de tokens |
| GET | /gold, /gold/{id} | Resultados Gold |
| POST, GET | /gold/report | Tablas Parquet y estadísticas de la colección |
| GET | /analytics | Métricas de la colección |
| POST | /benchmark | Benchmark en segundo plano |
| GET | /benchmark/results | Informes de benchmark |
| GET | /tasks/{id} | Estado de un trabajo en segundo plano |
| POST, GET | /datasets | Crear y listar datasets |
| GET | /datasets/{id}/export | Descargar un dataset |
| GET | /health/llm | Estado del módulo LLM y tokens consumidos |
| POST | /answer | Respuesta de Claude con citas (opcional) |
| POST | /datasets/drafts | Borradores de ejemplos para revisar (opcional) |

`/scrape/batch`, `/crawl` y `/process/batch` admiten `?background=true`.

Las extracciones se guardan en `data/bronze`; envía `"store": false` para evitarlo.

Sin servidor: `python -m scripts.extraer https://www.python.org`

La API no tiene autenticación: no la expongas fuera de tu equipo. Tiene límite de peticiones
(`RATE_LIMIT_*` en `.env`).

Comprobar que Pandas y Polars coinciden con tus documentos: `python -m scripts.comparar_motores`

`/answer`, `/datasets/drafts` y `"rewrite": true` en `/search` necesitan `LLM_ENABLED=true` y
credenciales; sin ellas responden 503. Ver [Módulo LLM](docs/llm.md).

Benchmarks: `python -m scripts.benchmark --sizes 1000 100000`. Cierra programas pesados antes.

## Pruebas

```powershell
pytest                  # unitarias, sin Internet ni Lightpanda
pytest -m integration   # con Lightpanda real
pytest -m database      # con TEST_DATABASE_URL; crea y borra su propia base
```

## Documentación

- [Evaluación final](docs/evaluacion-final.md)
- [Módulo LLM opcional](docs/llm.md)
- [Conceptos y orden de lectura](docs/conceptos.md)
- [Arquitectura](docs/arquitectura.md)
- [Plan y pendientes](docs/plan.md)
- [Fase 0: entorno](docs/fase-0.md)
- [Fase 1: resultados](docs/fase-1.md)
- [Fase 2: Bronze](docs/fase-2.md)
- [Fase 3: Silver](docs/fase-3.md) y [sus algoritmos](docs/algoritmos-fase-3.md)
- [Fase 4: motores](docs/fase-4.md) y [Pandas y Polars por dentro](docs/pandas-y-polars.md)
- [Fase 5: benchmarks](docs/fase-5.md)
- [Fase 6: PostgreSQL](docs/fase-6.md)
- [Fase 7: deduplicación](docs/fase-7.md) y [sus algoritmos](docs/algoritmos-fase-7.md)
- [Fase 8: búsqueda](docs/fase-8.md) y [sus algoritmos](docs/algoritmos-fase-8.md)
- [Fase 9: optimización de contexto](docs/fase-9.md)
- [Fase 10: Gold](docs/fase-10.md)
- [Fase 11: API](docs/fase-11.md)
- [Fase 12: dashboard](docs/fase-12.md)
- [Fase 13: datasets](docs/fase-13.md)
- [Fase 14: seguridad y carga](docs/fase-14.md)
- [Decisiones](docs/decisiones.md)

## Licencia

[MIT](LICENSE)
