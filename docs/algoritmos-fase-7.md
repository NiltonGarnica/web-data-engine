# Algoritmos de la Fase 7

## MinHash

Para una función hash aleatoria *h*, el mínimo de A ∪ B pertenece a ambos conjuntos con probabilidad
igual a Jaccard:

$$P(\min h(A) = \min h(B)) = J(A,B)$$

Con *k* = 128 funciones, la fracción de mínimos iguales estima J, con error típico
$\sqrt{J(1-J)/k}$, como máximo 0,044.

```text
firma = [infinito] * k
para cada shingle x:
    para cada semilla s_i:
        firma[i] = min(firma[i], mezclar(x XOR s_i))
```

Tiempo O(n·k), espacio O(k): 1 kB por documento. Comparar dos firmas es O(k).
Limitación: estima; cerca del umbral se equivoca, y por eso aquí se confirma con Jaccard.

## LSH por bandas

La firma se divide en *b* = 32 bandas de *r* = 4 valores. Dos documentos son candidatos si coinciden
en alguna banda completa:

$$P(s) = 1 - (1 - s^r)^b$$

| Similitud | Probabilidad de ser candidato |
|---|---|
| 0,1 | 0,3 % |
| 0,5 | 87 % |
| 0,7 | 99,98 % |
| 0,85 | > 99,999 % |

Buscar cuesta O(b + candidatos) esperado en lugar de O(documentos). Más bandas: más recuperación y
más candidatos que confirmar.

## SimHash

```text
votos = [0] * 64
para cada shingle con peso w:
    h = hash64(shingle)
    para cada bit i: votos[i] += w si el bit es 1, si no -w
huella = bits con voto positivo
```

Tiempo O(n·64), espacio O(n) al calcular y 8 bytes por documento. Dos huellas se comparan contando
bits distintos (distancia de Hamming). Aproxima la similitud coseno entre vectores de frecuencias,
no Jaccard.

**Índice**: 4 bandas de 16 bits. Si difieren como mucho 3 bits, alguna banda es idéntica por el
principio del palomar, así que no se omite ninguna pareja a distancia ≤ 3.

Limitación: con textos cortos, un cambio pequeño altera muchos bits.

## Comparación

| | SHA-256 | Jaccard | MinHash + LSH | SimHash |
|---|---|---|---|---|
| Detecta | Idénticos | Parecidos | Parecidos | Parecidos |
| Exacto | Sí | Sí | No (confirmable) | No |
| Memoria por documento | 32 B | 8 B por shingle | 1 kB | 8 B |
| Buscar entre N | O(1) | O(N) | Casi O(1) | Casi O(1) hasta 3 bits |

## Densidad de contenido

$$densidad = \frac{texto - texto\ en\ enlaces}{texto}$$

Ver [algoritmos de la Fase 3](algoritmos-fase-3.md). Tiempo O(n) por medición.

## Segmentación

| Estrategia | Ventaja | Inconveniente |
|---|---|---|
| fixed | Tamaños parecidos, pocos fragmentos | Mezcla temas |
| paragraph | Unidad natural | Fragmentos muy cortos |
| heading | Coherencia temática | Tamaños desiguales |

Un bloque mayor que el límite se divide por búsqueda binaria del mayor prefijo que cabe. Supone que
`count` crece con el texto. El tiempo lo dominan las llamadas a `count`: O(log n) por corte, y
una por pieza al llenar fragmentos.
