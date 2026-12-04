# Algoritmos de la Fase 3

## SHA-256 (duplicado exacto)

Se calcula sobre el texto en minúsculas y con espacios normalizados. Iguales dan la misma huella.

```text
huella(texto) = sha256(unir(separar(minúsculas(texto))))
```

Tiempo O(n), espacio O(n). Limitación: cambiar una letra cambia toda la huella; por eso se
combina con Jaccard.

## Jaccard (duplicado aproximado)

Un *shingle* es una secuencia de 5 palabras. Con A y B los conjuntos de shingles:

$$J(A,B) = \frac{|A \cap B|}{|A \cup B|}$$

```text
si min(|A|,|B|) / max(|A|,|B|) < umbral: descartar     # cota superior, O(1)
comunes = |A ∩ B|
J = comunes / (|A| + |B| - comunes)
```

La cota es válida porque `|A ∩ B| <= min` y `|A ∪ B| >= max`. Tiempo O(min(|A|,|B|)) por pareja y
O(n) parejas por documento; espacio O(|A|+|B|). Umbral por defecto 0,85, configurable.
Alternativas: SimHash y MinHash (Fase 7) son más rápidos, pero aproximados.

## Densidad de contenido

Los menús son casi todo enlaces; un artículo, casi todo texto fuera de ellos.

```text
total = texto sin enlaces del cuerpo
actual = cuerpo
repetir:
    mejor = hijo con más texto sin enlaces
    si texto(mejor) < 0.85 * total o pierde el h1: parar
    actual = mejor
```

Como se compara siempre con el total inicial, la pérdida no se acumula: como máximo 15 %.
Tiempo O(n·p), con p la profundidad recorrida. Limitación: páginas formadas sobre todo por enlaces.

## Segmentación

Un recorrido con pila emite bloques (encabezado, párrafo, lista, código, cita, tabla) y conserva la
ruta de encabezados. Tiempo O(n).
