# Fase 2 — Bronze

Fecha: 2026-12-03. Unitarias: **90 superadas**. Integración: **15 superadas**.

```text
data/bronze/
  content/ab/<sha256>.bin   bytes originales o DOM renderizado, inmutables
  documents/<id>.json       registro de cada extracción
```

- **Fidelidad**: se guardan los bytes recibidos (tras descomprimir HTTP), sin recodificar.
- **Trazabilidad**: cada registro tiene un `id` propio; Silver lo referenciará. `/documents/{id}`
  se reconstruye desde Bronze, sin volver a la web.
- **Integridad**: cada lectura recalcula el SHA-256. Si no coincide, se devuelve un error.
- **Sin repetición**: el mismo contenido se guarda una vez aunque haya varias extracciones.
- **Escritura atómica**: primero el contenido y después el registro.

## Verificación real

Cinco extracciones, dos de la misma URL: 5 registros y 8 archivos de contenido en lugar de 10.

| URL | Bytes originales | Bytes renderizados | Enlaces |
|---|---|---|---|
| es.wikipedia.org/wiki/PostgreSQL | 202725 | 211166 | 309 |
| books.toscrape.com (dos veces) | 51294 | 50958 | 73 |
| postgresql.org, tipos de índice | 26191 | 26483 | 55 |
| quotes.toscrape.com/js | 5808 | 8985 | 5 |

## Defecto hallado y corregido

Al guardar 64 veces a la vez el mismo contenido, Windows rechazaba el reemplazo del archivo
mientras otro hilo lo leía. Se corrigió con un candado y reintentos breves.

## Limitaciones

- `GET /bronze` lee todos los registros: coste O(n) hasta que la Fase 6 los indexe en PostgreSQL.
  Un registro dañado hace fallar el listado, en lugar de ocultarse.
- Un corte entre ambas escrituras puede dejar contenido sin referencias; aún no hay limpieza.
- Las extracciones fallidas no generan registro (llegarán con `scraping_jobs`).
- Los parsers de JSON y Markdown como documentos no se incluyen: Bronze solo recibe HTML.
- En Windows, una ruta de proyecto muy larga puede superar el límite de 260 caracteres. Usa
  `DATA_DIRECTORY` con una ruta corta.
