# Fase 3 — Silver

Fecha: 2026-12-03. Unitarias: **133 superadas**. Integración: **15 superadas**.

```text
Bronze -> limpiar -> contenido principal -> bloques -> sin repetidos
       -> calidad -> validar -> comparar duplicados -> data/silver/documents/<id>.json
```

## Principios

- Bronze no se modifica; solo cambia su `processing_status`.
- Cada regla se puede desactivar y deja registro: cuántos elementos quitó, caracteres y muestras.
- Un elemento con más del 30 % del texto (`protect_ratio`) o con el `h1` no se elimina.
- El contenido principal debe contener el `h1` y la mitad del texto sin enlaces (marca semántica)
  o el 85 % (densidad). Si nada lo cumple, se conserva todo el cuerpo.
- Solo se convierten valores inequívocos: `1,234` y `007` quedan como texto.

## Evaluación real

Tiempo de construir Silver: mediana de 9 repeticiones en el equipo de desarrollo. Es orientativo;
el Benchmark Engine es la Fase 5.

| Página | Original | Silver | Reducción | Método | Calidad | ms |
|---|---|---|---|---|---|---|
| postgresql.org, índices | 6856 | 6111 | 11 % | density | 0,993 | 11,6 |
| es.wikipedia.org, PostgreSQL | 23287 | 21599 | 7 % | main | 0,967 | 32,2 |
| quotes.toscrape.com/js | 1485 | 1454 | 2 % | density | 0,940 | 2,3 |
| books.toscrape.com | 1809 | 1313 | 27 % | density | 0,796 | 20,6 |
| python.org | 6651 | 5925 | 11 % | body + reglas | 0,936 | 16,9 |
| docs.python.org, asyncio | 5077 | 2761 | 46 % | role=main | 0,935 | 7,3 |
| example.com | 911 | 917 | — | body | 0,736 | 0,4 |

Una segunda extracción de books.toscrape.com se marcó `exact_duplicate`. En example.com Silver
ocupa más porque separa los bloques con línea en blanco.

Encabezados perdidos: Contenidos (Wikipedia), Submit correction (PostgreSQL) y menús de
docs.python.org. El título de asyncio se conserva sin el símbolo ¶.

Es una revisión de 7 páginas, no una medida de precisión: faltaría un corpus etiquetado.

## Comparación con Trafilatura 2.4.0

| Página | Silver (caracteres) | Trafilatura | Silver ms | Trafilatura ms |
|---|---|---|---|---|
| postgresql.org | 6111 | 6067 | 11,6 | 18,1 |
| es.wikipedia.org | 21599 | 19315 | 32,2 | 81,8 |
| quotes.toscrape.com | 1454 | 1134 | 2,3 | 6,9 |
| books.toscrape.com | 1313 | 319 | 20,6 | 31,8 |
| python.org | 5925 | 1545 | 16,9 | 24,2 |
| docs.python.org | 2761 | 2173 | 7,3 | 18,9 |

Más caracteres no significa mejor calidad: Trafilatura filtra más. Silver prefiere conservar.

## Puntuación de calidad

Suma ponderada: longitud 0,30; prosa 0,25; estructura 0,15; codificación 0,10; título 0,10;
idioma 0,05; HTTP correcto 0,05. Los pesos son una heurística, no están aprendidos de datos.

## Limitaciones

- Publicidad y menús se reconocen por marcas explícitas; los menús en `div` sin marca pueden quedar.
- Jaccard compara con todos los documentos (O(n)) y guarda shingles en memoria; la Fase 7 añade
  SimHash y MinHash.
- El índice de duplicados no se comparte entre procesos: usar un solo worker de uvicorn.
- Las palabras se separan con `\w+`: poco preciso en idiomas sin espacios, como el chino.
- `published_at` solo reconoce fechas ISO.
