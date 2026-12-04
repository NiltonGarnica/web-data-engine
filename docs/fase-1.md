# Fase 1 — Resultados

Fecha: 2026-12-03. Unitarias: **76 superadas**. Integración con Lightpanda real: **14 superadas**.
Instalación limpia en un entorno nuevo: 76 unitarias superadas.

## Extracciones reales

Una sola ejecución con concurrencia 5. Incluye robots.txt, red y esperas de cortesía:
**no es un benchmark**.

| URL | Estado | HTTP | ms | Encabezados | Enlaces | Tablas |
|---|---|---|---|---|---|---|
| example.com | success | 200 | 660 | 0 | 1 | 0 |
| github.com (redirigida desde http) | success | 200 | 3938 | 29 | 109 | 0 |
| postgresql.org, tipos de índice | success | 200 | 2170 | 8 | 55 | 2 |
| es.wikipedia.org/wiki/PostgreSQL | success | 200 | 1640 | 23 | 309 | 6 |
| quotes.toscrape.com/js (generada por JS) | success | 200 | 1786 | 1 | 5 | 0 |
| books.toscrape.com | success | 200 | 2784 | 21 | 73 | 0 |
| python.org | success | 200 | 543 | 14 | 128 | 1 |
| httpbin.org/status/404 | http_error | 404 | 597 | 0 | 0 | 0 |
| no-existe.invalid | failed: dns_error | — | 1534 | — | — | — |
| 169.254.169.254 | failed: unsafe_destination | — | 2 | — | — | — |

GitHub y Wikipedia omitieron un script demasiado grande (`oversized_subrequest`).

## Defectos hallados y corregidos

1. Wikipedia y GitHub cerraban la conexión por el límite de mensaje CDP (D4).
2. `example.com` fallaba por certificado raíz ausente en Windows (D8).
3. `normalize_url` aceptaba hosts inválidos tras IDNA (hallado por Hypothesis).
4. El texto partía frases en cada `<b>` o `<a>`.

Control: al retirar la defensa WebSocket, la prueba del canario falla, así que sí detecta fugas.

## Limitaciones

- Sin iframes, WebSocket, cookies ni POST de páginas.
- Solo HTML: PDF y otros devuelven `unsupported_content`.
- El texto incluye menús; su limpieza es la Fase 3. No se evalúa visibilidad CSS.
- `robotparser` aplica la primera regla coincidente, no la más larga.
- robots.txt se consulta para documentos, no para subrecursos.
- Los trabajos son síncronos y no se guardan (`/jobs` llega con PostgreSQL).
