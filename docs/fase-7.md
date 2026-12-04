# Fase 7 — Deduplicación y segmentación

Fecha: 2026-12-03 (hora local). Unitarias: **262 superadas**. PostgreSQL: **22**. Lightpanda: **16**.
Datos: [JSON](benchmarks/duplicados-2026-12-03.json). Teoría: [algoritmos](algoritmos-fase-7.md).

## Cómo decide ahora el motor

```text
huella SHA-256 igual ------------------------------> duplicado exacto
MinHash LSH propone candidatos -> Jaccard exacto --> casi duplicado (umbral 0,85)
```

LSH puede omitir una pareja, pero no inventarla: Jaccard siempre confirma. Con umbrales menores de
0,7 se compara con todos. Una prueba comprueba que el resultado coincide con la fuerza bruta.

## Evaluación

Textos sintéticos de 400 palabras con distribución tipo Zipf. Parte tiene una copia con 1 a 40
palabras cambiadas o un tramo eliminado. La verdad es Jaccard exacto ≥ 0,85. Una ejecución.

| Documentos | Parejas | Todas contra todas | Firma + LSH + confirmación | Veces |
|---|---|---|---|---|
| 500 | 124.750 | 0,42 s | 0,09 s | 4,5 |
| 2.000 | 1.999.000 | 9,06 s | 0,35 s | 26 |
| 5.000 | 12.497.500 | 56,49 s | 0,89 s | 63 |

La referencia es la implementación anterior, con conjuntos de Python. La versión con arrays, que
tarda más por pareja (73,7 s), se descartó como referencia: habría exagerado la mejora. Calcular los
shingles es igual en ambos casos y no se incluye.

| Método (2.000 documentos) | Precisión | Recuperación |
|---|---|---|
| LSH + Jaccard exacto | 1,000 | 1,000 |
| LSH + estimación MinHash | 0,900 | 0,992 |
| SimHash, distancia ≤ 3 | 0,960 | 0,469 |
| SimHash, distancia ≤ 6 | 0,835 | 0,856 |
| SimHash, distancia ≤ 10 | 0,674 | 0,989 |

Con 5.000 documentos, LSH + Jaccard también dio 1,000 y 1,000.

- Error medio de MinHash en los candidatos: 0,022–0,024.
- Los shingles ocupan 3,1 kB por documento en array frente a 45,6 kB en conjunto. No incluye las
  tablas LSH ni la firma (1 kB).

## Conclusiones

- **LSH con confirmación** es la opción elegida: rápida y sin errores observados.
- **SimHash no sirve solo** para este criterio: el umbral habitual de 3 bits pierde más de la mitad.
  No usa el mismo concepto de similitud que Jaccard, así que esto no lo descalifica para otros usos.
- El índice de SimHash es rápido, pero calcular su huella tardó más que la firma MinHash (2,1 s frente
  a 0,8 s con 5.000 documentos, sin contar los shingles de MinHash).

## Segmentación

`chunk(bloques, estrategia, límite, count)` con `fixed` (con solapamiento opcional), `paragraph` y
`heading`. Hypothesis comprueba que ningún fragmento supera el límite y que no se pierde texto. El
límite por tokens usa la misma función: en la fase de tokens `count` será el tokenizador del modelo.

## Verificación

Seis mutaciones. Se detectaron 5; la del límite con solapamiento sobrevivió y se añadió una prueba
que la detecta.

## Limitaciones

- Datos sintéticos de longitud fija; faltaría un corpus real etiquetado.
- El índice vive en memoria y se reconstruye al arrancar.
- La segmentación semántica (opcional) queda para cuando haya embeddings.
- Idiomas sin espacios: `\w+` no separa palabras.
