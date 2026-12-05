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

# Conceptos de las Fases 4 a 13

**DataFrame**: tabla en memoria con columnas tipadas. Ver [Pandas y Polars por dentro](pandas-y-polars.md).

**Recuperación de información**: encontrar, entre muchos textos, los que responden a una pregunta.
Un **índice invertido** guarda, para cada palabra, en qué fragmentos aparece; así no hay que leerlos
todos. **TF-IDF** y **BM25** puntúan cada fragmento según cuántas veces aparecen las palabras de la
pregunta y lo raras que son en la colección. Ver [algoritmos de la Fase 8](algoritmos-fase-8.md).

**Embeddings**: vectores de números que representan el significado; dos textos con ideas parecidas
quedan cerca aunque usen otras palabras. Aquí son opcionales y no hay modelo instalado.

**Optimización de contexto**: un LLM cobra y rinde según los tokens que recibe. En vez de enviar
la página entera, se eligen los fragmentos más útiles sin pasar de un presupuesto. **MMR** evita
elegir dos fragmentos que dicen lo mismo. Ver [Fase 9](fase-9.md).

**Token**: trozo de texto con el que trabaja un modelo; suele ser una palabra corta o parte de una
larga. Aquí se cuentan de forma aproximada.

**Prompt injection**: texto en una página que intenta dar órdenes al modelo («ignora tus
instrucciones»). Por eso el contexto se trata siempre como datos. Ver [Fase 14](fase-14.md).

**Dataset de entrenamiento**: ejemplos con los que se ajusta un modelo. Se divide en
**entrenamiento** (aprende), **validación** (se ajusta) y **prueba** (se evalúa al final). Si el
mismo texto, o uno casi igual, aparece en entrenamiento y en prueba hay **contaminación**: el modelo
parece mejor de lo que es. Ver [Fase 13](fase-13.md).

**Documento frente a ejemplo**: una página extraída es material; un ejemplo de instrucción tiene
pregunta y respuesta revisada. No son lo mismo y el motor no convierte uno en otro.

**Benchmark justo**: comparar velocidades solo si los resultados son idénticos, en procesos
aislados, con repeticiones y declarando el equipo. Ver [Fase 5](fase-5.md).

# Orden de lectura recomendado

1. [Conceptos](conceptos.md) (este archivo).
2. [Arquitectura](arquitectura.md).
3. Fases 1 a 3: [extracción](fase-1.md), [Bronze](fase-2.md), [Silver](fase-3.md) y
   [sus algoritmos](algoritmos-fase-3.md).
4. [Pandas y Polars](pandas-y-polars.md), [Fase 4](fase-4.md) y [benchmarks](fase-5.md).
5. [Duplicados](algoritmos-fase-7.md) y [búsqueda](algoritmos-fase-8.md).
6. [Contexto](fase-9.md), [Gold](fase-10.md) y [datasets](fase-13.md).
7. [Seguridad y carga](fase-14.md) y la [evaluación final](evaluacion-final.md).
