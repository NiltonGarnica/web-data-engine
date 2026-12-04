# Fase 8 — Recuperación y relevancia

Fecha: 2026-12-04 (hora local). Unitarias: **283 superadas**. Lightpanda: **16**. PostgreSQL: **22**. Mutaciones detectadas: 6 de 6.
Datos: [JSON](benchmarks/busqueda-2026-12-04.json). Consultas: [etiquetas](../benchmarks/consultas.json).
Teoría: [algoritmos](algoritmos-fase-8.md).

## Qué hace

`POST /search` recibe una consulta y devuelve los fragmentos más relevantes con su origen: URL,
documento Silver y Bronze, bloques y ruta de encabezados. Con `url`, extrae, limpia y busca solo
en esa página.

Métodos: `tfidf`, `bm25`, `hybrid` (BM25 y TF-IDF fusionados con RRF; por defecto) y `embeddings`.
**No hay ningún modelo de embeddings instalado**: el método responde 503 hasta configurarlo. La
interfaz está lista y probada con un modelo de juguete.

Ejemplo real con la página de tipos de índice de PostgreSQL 16 y la pregunta
«¿Cómo funcionan los índices B-Tree?»: primer resultado, la sección 11.2.1 B-Tree. Búsqueda en
0,12 ms tras indexar en 10,9 ms.

## Evaluación

36 consultas sobre 15 páginas de la documentación de PostgreSQL 16, con una sección correcta cada
una, etiquetadas **antes** de ejecutar ninguna búsqueda. Fragmentos por sección de 200 palabras:

| Grupo | Consultas | Método | MRR | Acierto@1 | Acierto@5 |
|---|---|---|---|---|---|
| Palabras literales | 16 | TF-IDF | 1,000 | 1,000 | 1,000 |
| | | BM25 | 0,958 | 0,938 | 1,000 |
| | | Híbrido | 1,000 | 1,000 | 1,000 |
| Paráfrasis | 12 | TF-IDF | 0,434 | 0,250 | 0,750 |
| | | BM25 | 0,478 | 0,333 | 0,750 |
| | | Híbrido | 0,440 | 0,250 | 0,750 |
| Español sobre texto en inglés | 8 | TF-IDF | 0,438 | 0,375 | 0,500 |
| | | BM25 | 0,500 | 0,500 | 0,500 |
| | | Híbrido | 0,500 | 0,500 | 0,500 |
| **Total** | 36 | Híbrido | 0,702 | 0,639 | 0,806 |

Todas las búsquedas tardaron menos de 0,2 ms (mediana) sobre 283–1.087 fragmentos.

Por estrategia de fragmentos (híbrido, MRR): sección de 200 palabras 0,702; sección de 100 0,676;
tamaño fijo 0,567; párrafo 0,598. La métrica favorece las secciones: un fragmento de tamaño fijo
cuenta solo por el encabezado de su primer bloque.

## Interpretación

- Con las palabras exactas, los tres métodos casi no fallan.
- Con otras palabras, la mitad no llega al primer puesto: «reclaim storage after deleting many rows»
  no encuentra «recovering disk space». Es el límite de los métodos léxicos.
- Entre idiomas solo acierta cuando hay términos compartidos (`B-Tree`, `autovacuum`, `pg_dumpall`).
  Las preguntas sin ellos fallan siempre.
- El híbrido no supera claramente a BM25: ambos métodos léxicos fallan en las mismas consultas.
  Aportaría más con embeddings, que fallan en otros casos.
- 36 consultas y un solo autor: las diferencias de unas centésimas no son significativas.

## Defecto corregido

Los encabezados de PostgreSQL terminaban en «#», un enlace permanente no reconocido por la limpieza.

## Limitaciones

- Sin embeddings, no hay búsqueda semántica ni entre idiomas.
- Raíces de palabra muy simples: solo quitan plurales y la «e» final.
- Avisos como «Tip» o «Note» aparecen como encabezados y alteran la ruta de los fragmentos.
- El índice se reconstruye en memoria al cambiar los documentos o los parámetros.
