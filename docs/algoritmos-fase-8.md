# Algoritmos de la Fase 8

**Término**: palabra en minúsculas, sin acentos, sin palabras vacías y con raíz ligera. «Índices»,
«índice», «indexes» e «index» dan «indic» o «index». «B-Tree» da `b`, `tre` y `b-tre`.

**Índice invertido**: para cada término, los fragmentos que lo contienen y cuántas veces. Construirlo
cuesta O(total de términos). Una búsqueda solo recorre las listas de sus términos.

## TF-IDF con coseno

$$w(t,d) = (1 + \ln tf) \cdot \left(\ln\frac{1+N}{1+df} + 1\right)$$

Un término pesa más si se repite en el fragmento y si aparece en pocos fragmentos. La consulta y
cada fragmento son vectores; se comparan por el ángulo:

$$\cos(q,d) = \frac{q \cdot d}{\lVert q\rVert\,\lVert d\rVert} \in [0, 1]$$

Tiempo de búsqueda: O(suma de las listas de los términos de la consulta).

## BM25

$$BM25(q,d) = \sum_{t \in q} IDF(t)\,\frac{tf\,(k_1+1)}{tf + k_1\left(1 - b + b\,\frac{|d|}{avgdl}\right)}$$

$$IDF(t) = \ln\left(1 + \frac{N - df + 0{,}5}{df + 0{,}5}\right)$$

- k₁ = 1,5: repetir un término ayuda cada vez menos (saturación).
- b = 0,75: un fragmento largo necesita más coincidencias.

Mismo coste que TF-IDF. A diferencia del coseno, la puntuación no está acotada.

## Reciprocal Rank Fusion

$$RRF(d) = \sum_{m} \frac{1}{k + posición_m(d)}, \quad k = 60$$

Usa solo el orden, así que no hace falta que las puntuaciones de cada método sean comparables.
k = 60 amortigua la diferencia entre el primer y el segundo puesto. Coste O(suma de las listas).

## Coseno denso

Para embeddings: O(n·d) con n fragmentos de dimensión d. Una norma cero da 0.

## Métricas

- **Acierto@k**: fracción de consultas con la sección correcta entre los k primeros.
- **MRR**: media de 1 / puesto de la respuesta correcta (0 si no aparece).
- **nDCG@10** con una única respuesta correcta: 1 / log₂(puesto + 1).
