# Registro de decisiones

**D1. Una conexión CDP por página.** Lightpanda no admite más. Un semáforo limita a
`MAX_CONCURRENT_PAGES` (5).

**D2. El navegador no accede a la red; todo pasa por `SafeFetcher`.** Lightpanda sigue
redirecciones sin avisar y alcanza el anfitrión, así que validar solo la URL inicial no protege.
`SafeFetcher` valida la IP al conectar, lo que evita también DNS rebinding.
Coste: subpeticiones sin cookies y solo GET/HEAD; algunas SPA no cargarán completas.

**D3. WebSocket, WebRTC y Workers se deshabilitan por script.** Es defensa en profundidad, no
aislamiento. Recomendado y pendiente de autorización: recrear Lightpanda con
`--block-private-networks`.

**D4. Recursos de más de 740 000 bytes no se envían por CDP.** Un script se omite
(`oversized_subrequest`); un documento se analiza sin ejecutar JS (`not_rendered_cdp_limit`).
Alternativa: `--cdp-max-message-size`, que requiere recrear el contenedor.

**D5. ProactorEventLoop en Windows.** Playwright necesita subprocesos y `uvicorn --reload` usa
otro loop. Psycopg asíncrono no admite Proactor: en la Fase 6 se usará SQLAlchemy síncrono en hilos.

**D6. Selectolax como único parser por ahora.** BeautifulSoup y Trafilatura se evaluarán en la
Fase 3, cuando haya limpieza que comparar.

**D7. robots.txt inalcanzable o 5xx implica no acceder** (RFC 9309).

**D8. Certificados: certifi más el almacén del sistema.** El de Windows no validaba example.com.

**D9. El parsing va en un hilo.** No bloquea el event loop; para CPU sostenida se medirá un
pool de procesos.

## Dependencias

| Dependencia | Motivo |
|---|---|
| fastapi, uvicorn | API REST y servidor |
| pydantic, pydantic-settings | Esquemas y configuración |
| playwright | Cliente CDP |
| httpx, httpcore, certifi | Descarga con control de conexión y TLS |
| selectolax | Parser HTML |

**D10. Bronze en archivos direccionados por SHA-256.** Evita documentos grandes en PostgreSQL,
elimina duplicados exactos y permite verificar la integridad. La Fase 6 guardará referencias.

**D11. Se guardan la respuesta original y el DOM renderizado.** El original es la evidencia; el
renderizado contiene lo generado por JavaScript. Son archivos distintos y trazables.

**D12. El contenido ajeno se sirve como descarga.** `/bronze/{id}/content` usa
`application/octet-stream` y `attachment` para que su HTML no se ejecute en el origen de la API.

**D13. Un fallo de disco no descarta la extracción.** Se devuelve con el aviso `storage_error` y
sin `bronze_id`. `Set-Cookie` no se guarda.

**D14. Extractor propio en lugar de Trafilatura o BeautifulSoup (cierra D6).** Trafilatura perdió
gran parte de las páginas de listado, no registra qué elimina y tardó más en las 6 páginas
comparadas. Se necesita trazabilidad por regla. No se añaden dependencias.

**D15. Conservar ante la duda.** La selección agresiva corresponde a Gold, según la consulta.

**D16. Fechas de tablas como texto ISO con tipo por columna.** Evita ambigüedad al releer JSON.

**D17. Reprocesar crea otra versión Silver.** No sobrescribe y no se compara consigo misma.

**D18. El contrato vive en la interfaz, no en cada motor.** Sin reglas comunes, la comparación de
velocidad mediría resultados distintos.

**D19. Esquema obligatorio en formatos de texto.** Cada motor infiere tipos de forma diferente.

**D20. Pandas con tipos Arrow.** Nulos reales, y los enteros con nulos no pasan a decimal.

**D21. Dependencias nuevas:** pandas y polars (motores a comparar), pyarrow (tipos, Parquet y
JSONL de Pandas). NumPy llega a través de Pandas. DuckDB se evaluará en la Fase 5.

**D22. Operaciones declarativas.** `PipelineSpec` describe la secuencia en datos validados, sin
ejecutar código recibido, y la misma sirve para todos los motores.

**D23. Medir en procesos aislados.** Un motor no hereda memoria, cachés ni hilos de otro.

**D24. Sin equivalencia no hay comparación.** Se compara el resultado completo, no una muestra.

**D25. Desactivar la limitación de energía solo en el proceso medido.** No cambia el sistema, y sin
ello los motores de un hilo salían perjudicados.

**D26. No forzar tamaños.** Un tamaño que no cabe en memoria se omite y se declara.

**D27. psutil y numpy.** psutil mide memoria y CPU; numpy genera datos y compara resultados.

**D28. Archivos como fuente de verdad y PostgreSQL como índice.** Una caída de la base no pierde
trabajo y otra computadora reconstruye las tablas con migraciones.

**D29. SQLAlchemy síncrono en hilos.** Consecuencia de D5.

**D30. Base de datos opcional.** Las fases anteriores siguen funcionando sin ella.

**D31. Cada prueba crea y borra su propia base.** Nunca se usa una existente.

**D32. Dependencias nuevas:** sqlalchemy (acceso y modelos), alembic (migraciones), psycopg
(controlador). No se añade Docker Compose: PostgreSQL ya existe en Windows.

**D33. MinHash LSH propone y Jaccard exacto confirma.** Con la estimación sola, la precisión bajó a
0,90; con confirmación fue 1,00 y el coste añadido, despreciable.

**D34. SimHash se implementa, pero no decide.** A 3 bits recuperó el 47 % de las parejas reales.

**D35. Hash estable (BLAKE2b) en lugar de `hash()`.** El de Python cambia en cada proceso; las firmas
deben poder compararse y guardarse.

**D36. Sin dependencias nuevas.** `datasketch` cubre MinHash, pero implementarlo es objetivo
académico y NumPy ya estaba.

**D37. PostgreSQL 16 del proyecto en Docker, puerto 5433 (sustituye la última frase de D32).** Aislado
del servicio de Windows y repetible en otra computadora. La contraseña se genera al azar en `.env`.

**D38. Métodos léxicos deterministas primero.** No necesitan modelo ni GPU y son explicables. Los
embeddings quedan como opción; no se añade un modelo sin una necesidad medida.

**D39. Fragmentos por sección por defecto.** Dio el mejor MRR en la evaluación.

**D40. Consultas etiquetadas antes de medir.** Evita ajustar el motor a sus propios resultados.

**D41. MMR por defecto; ACO experimental.** Ver la comparación de la Fase 9.

**D42. Contador de tokens aproximado y reemplazable.** Un tokenizador exacto exige elegir modelo y,
a menudo, conexión. Las respuestas indican si el recuento es exacto.

**D43. Las referencias cuentan en el presupuesto.** Si el documento completo cuesta menos, se envía
completo.

**D44. Gold guarda el contexto completo, no solo referencias.** Lo que recibió un LLM debe poder
auditarse aunque cambien las reglas de limpieza después.

**D45. Las tablas Gold son Parquet escritas con Polars.** Formato columnar, legible por cualquier
motor y producido por el código ya verificado en la Fase 4.

**D46. Trabajos en segundo plano dentro del proceso, sin Redis ni Celery.** Con un solo proceso de
servidor basta; la sección «Tecnologías futuras» de la especificación los reserva para cuando haya
una necesidad medible.

**D47. Panel renderizado en el servidor (Jinja2 + HTMX).** Sin compilación de JavaScript; reutiliza
los servicios de la API. Dependencias nuevas: jinja2 y python-multipart (formularios).

**D48. Bibliotecas del navegador desde CDN con versión fija.** Evita guardar código de terceros en
el repositorio; la CSP limita los orígenes. Alternativa si hace falta trabajar sin conexión:
copiarlas en `app/static`.

**D49. División por grupos, no por registro.** Evita que una misma fuente o un texto casi igual
aparezca en entrenamiento y prueba. Coste: proporciones menos exactas con pocas fuentes.

**D50. Los ejemplos de entrenamiento no se generan.** Solo se importan revisados; la generación con
LLM se decidirá después del proyecto.

**D51. Prompt injection: marcar, no borrar.** Borrar podría quitar contenido legítimo y daría una
falsa sensación de seguridad.

**D52. Límite de peticiones en memoria.** Suficiente para un proceso; Redis queda para cuando haya
varios.

**D53. Cachés de datos inmutables (Silver, recuentos e índices).** Medido con Locust: de 7 a 52
peticiones por segundo con 50 usuarios. Dependencia de desarrollo nueva: locust.

**D54. Módulo LLM opcional y desactivado por defecto.** El motor no depende de un LLM; Claude
solo se usa donde los métodos deterministas fallan (paráfrasis, otros idiomas, respuestas
redactadas). Dependencia nueva: anthropic.

**D55. Reescritura fusionada con RRF, no sustituida.** La consulta original conserva su orden y
se fusiona con las reescritas; así una mala reescritura no borra un acierto literal.

**D56. Borradores, no datasets.** Lo que genera el modelo queda con `verified: false` fuera del
catálogo de datasets; mantiene D50: solo se publican ejemplos revisados por una persona.

**D57. Juez separado y configurable.** `LLM_JUDGE_MODEL` permite usar otro modelo para evaluar y
reducir el sesgo de que un modelo se puntúe a sí mismo.

