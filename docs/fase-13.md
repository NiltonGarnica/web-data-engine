# Fase 13 — Dataset Builder

Fecha: 2026-12-04 (hora local). Unitarias: **345 superadas**. PostgreSQL: **25**.

## Tres tipos, sin confundirlos

| Tipo | Origen | Formato del contenido |
|---|---|---|
| Documental | Documentos Silver (entero o por secciones) | `{"text", "source", "quality_score"}` |
| Instrucciones | Ejemplos revisados por una persona | `{"instruction", "input", "output"}` |
| Conversacional | Ejemplos revisados por una persona | `{"messages": [...]}` |

Un documento extraído **no** se convierte en ejemplo de entrenamiento: los de instrucciones y
conversaciones solo se importan, con `verified: true`. Generarlos con un LLM queda para después.

## Garantías

- **Derechos**: la licencia y la confirmación de uso son obligatorias; sin ellas, error 422.
- **Validación**: cada ejemplo se valida; los rechazos se listan con su motivo. Las conversaciones
  alternan usuario y asistente, terminan en el asistente y el mensaje de sistema solo va primero.
- **Duplicados**: huella SHA-256 del contenido normalizado.
- **Sin contaminación**: la misma fuente (o dominio) y los textos casi iguales (Jaccard ≥ 0,85, con
  MinHash LSH) van siempre a la misma división.
- **Reproducible**: la división depende de un hash de grupo y semilla; el mismo dataset con la misma
  semilla produce el mismo `content_hash` y las mismas divisiones.
- **Versiones**: repetir el nombre crea `v2`, `v3`…; una versión no se modifica.
- **Trazabilidad**: cada registro guarda su documento Silver y Bronze, URL y bloques de origen; el
  manifiesto guarda la petición completa.

Archivos: `data/datasets/<nombre>/v<n>/{manifest.json, train.jsonl, validation.jsonl, test.jsonl}`.
Exportación a CSV (sin columnas de lista; las conversaciones no admiten CSV), JSON, JSONL y Parquet.

| Ruta | Función |
|---|---|
| POST /datasets | Crear (documental o de ejemplos) |
| POST /datasets/preview | Contar registros sin guardar |
| GET /datasets, /datasets/{id} | Listado y manifiesto |
| GET /datasets/{id}/records | Registros, por división |
| GET /datasets/{id}/export | Descarga en `format` y `split` |

En el panel: `/ui/datasets` (documental, con previsualización y descarga).

## Prueba real

Documentación de PostgreSQL: 17 documentos, 2 descartados por duplicados, 15 fuentes, 391 registros
de hasta 300 tokens (139.893 en total), construido en 0,19 s.

Con la semilla 13 la división de prueba quedó **vacía**: 15 grupos son pocos para un reparto por
grupos 80/10/10. El manifiesto lo avisa. Con la semilla 7: 227, 107 y 57 registros.

## Defectos o hallazgos

- Mis datos de prueba compartían vocabulario y el sistema los trató, correctamente, como casi
  duplicados: todos fueron a la misma división. Se corrigió la prueba y se añadió otra que lo verifica.

## Limitaciones

- Con pocas fuentes, las proporciones reales se alejan de las pedidas.
- La declaración de derechos es responsabilidad de quien crea el dataset: el motor no verifica
  licencias.
- No se generan preguntas y respuestas (requiere LLM).
