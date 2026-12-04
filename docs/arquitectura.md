# Arquitectura

## Fase 1 (implementada)

```text
FastAPI -> Scraper -> RobotsPolicy -> HostRateLimiter
              |
              +-> SafeFetcher ----------------> Internet (único punto de salida)
              |       ^
              |       | subpeticiones interceptadas
              +-> LightpandaClient -> CDP -> Lightpanda (ejecuta JS)
              |
              +-> parsers (en un hilo) -> ScrapeResult
```

| Módulo | Responsabilidad |
|---|---|
| `core/security.py` | Validar URLs e IPs de destino |
| `scraping/safe_fetcher.py` | Descargar con límites, redirecciones validadas e IP fijada |
| `scraping/browser_manager.py` | Conexiones CDP, concurrencia y cierre |
| `scraping/lightpanda_client.py` | Renderizar sin dar red al navegador |
| `scraping/scraper.py` | Orquestar, reintentar y medir |
| `scraping/crawler.py` | Descubrir enlaces (crawling) |
| `parsers/` | Interpretar HTML, sin red ni estado |

## Fases posteriores

```text
ScrapeResult -> Bronze (archivos) -> Silver (limpio) -> Gold (relevante)
                        |               |                 |
                        +------ PostgreSQL (referencias y trazabilidad)
```

`source_html` y `content_hash` conservan la respuesta original para Bronze.
`rendered_html` es el DOM tras ejecutar JavaScript.
