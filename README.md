# Web Data Engine

Motor de extracción y procesamiento de información web para sistemas de IA.
**Estado: Fases 0 a 5 terminadas.** El resto está en [docs/plan.md](docs/plan.md).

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
Copy-Item .env.example .env
```

No hace falta `playwright install`: solo se usa como cliente CDP.

## Uso

```powershell
uvicorn app.main:app --reload --loop asyncio:ProactorEventLoop
```

En Windows `--loop` es obligatorio junto a `--reload` (decisión D5). Documentación interactiva
en <http://localhost:8000/docs>.

| Método | Ruta | Función |
|---|---|---|
| GET | /health | Estado del servicio |
| GET | /health/browser | Abre una página CDP real |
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

Las extracciones se guardan en `data/bronze`; envía `"store": false` para evitarlo.

Sin servidor: `python -m scripts.extraer https://www.python.org`

La API no tiene autenticación: no la expongas fuera de tu equipo.

Comprobar que Pandas y Polars coinciden con tus documentos: `python -m scripts.comparar_motores`

Benchmarks: `python -m scripts.benchmark --sizes 1000 100000`. Cierra programas pesados antes.

## Pruebas

```powershell
pytest                  # unitarias, sin Internet ni Lightpanda
pytest -m integration   # con Lightpanda real
```

## Documentación

- [Arquitectura](docs/arquitectura.md)
- [Plan y pendientes](docs/plan.md)
- [Fase 0: entorno](docs/fase-0.md)
- [Fase 1: resultados](docs/fase-1.md)
- [Fase 2: Bronze](docs/fase-2.md)
- [Fase 3: Silver](docs/fase-3.md) y [sus algoritmos](docs/algoritmos-fase-3.md)
- [Fase 4: motores](docs/fase-4.md) y [Pandas y Polars por dentro](docs/pandas-y-polars.md)
- [Fase 5: benchmarks](docs/fase-5.md)
- [Decisiones](docs/decisiones.md)
- [Conceptos](docs/conceptos.md)
