# Conceptos de la Fase 1

**Scraping** es extraer información de una página. **Crawling** es descubrir y recorrer enlaces.
Aquí `crawler.py` decide *a dónde ir* y `scraper.py` *qué obtener*.

**Parsing** es convertir texto en una estructura. El HTML se vuelve un árbol del que se leen
títulos, enlaces y tablas. **Preprocesar** es limpiar lo ya interpretado (Fase 3).

**WebSocket** es un canal abierto en ambos sentidos sobre TCP. En HTTP cada pregunta recibe una
respuesta; en WebSocket ambos lados envían mensajes cuando quieren.

**CDP** (Chrome DevTools Protocol) son mensajes JSON sobre ese canal, por ejemplo
`{"method": "Page.navigate"}`. Playwright los envía por nosotros.

**Serializar** es convertir un objeto en texto o bytes (Pydantic a JSON); deserializar es lo
contrario, validando los datos al entrar.

**Mapper** es código que traduce entre representaciones: `parse_html` pasa del árbol HTML a
`ParsedDocument`.

**Concurrencia y event loop**: mientras una página espera la red, Python atiende otras. Un
cálculo largo lo bloquearía todo; por eso el parser corre en un hilo.

**SSRF** es engañar a un servidor para que visite direcciones internas. **DNS rebinding** lo
intenta cambiando la IP entre la comprobación y el uso. Por eso se valida la IP exacta al conectar.

# Conceptos de las Fases 2 y 3

**Arquitectura Medallion**: Bronze conserva lo original, Silver lo limpia y Gold prepara lo útil.
Si una regla de limpieza cambia, se vuelve a generar Silver desde Bronze sin visitar la web.

**Idempotencia**: aplicar una normalización dos veces da lo mismo que una.

**Direccionamiento por contenido**: el nombre del archivo es su huella SHA-256; lo idéntico
comparte archivo y cualquier alteración se detecta.
