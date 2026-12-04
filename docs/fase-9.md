# Fase 9 — Adaptive Context Optimizer

Fecha: 2026-12-04 (hora local). Unitarias: **299 superadas**. Lightpanda: **16**. Mutaciones
detectadas: 7 de 7. Las pruebas de PostgreSQL no se repitieron: esta fase no toca la base de datos.
Datos: [JSON](benchmarks/contexto-2026-12-04.json).

## Respuesta corta

**ACO no ofrece una mejora real.** Reduce la redundancia, pero no cubre más respuestas que elegir
los fragmentos más relevantes y deja menos espacio a la respuesta. Por eso el método por defecto es
**MMR**: misma cobertura que «más relevantes» con la mitad de redundancia. ACO queda como opción
experimental (`method: "aco"`).

## Qué hace `POST /optimize-context`

Recibe consulta y presupuesto de tokens. Devuelve un contexto con referencias numeradas a la fuente
y los tokens de cada etapa. Ejemplo real, «¿Cómo funcionan los índices B-Tree?» sobre la página de
tipos de índice de PostgreSQL 16 con 400 tokens:

| Etapa | Tokens |
|---|---|
| HTML original | 10.008 |
| Texto visible | 2.132 |
| Silver (limpio) | 1.844 |
| Sin duplicados | 1.844 |
| Seleccionado (3 fragmentos de 11.2.1 B-Tree) | 388 |

Reducción: 96,1 % frente al HTML y 79,0 % frente al texto limpio. Si el documento entero cabe y
cuesta menos que los fragmentos con sus referencias, se envía entero (`whole_documents`).

**Los tokens son aproximados** (`exact_tokens: false`): una pieza cada 4 caracteres de palabra. El
tokenizador real del modelo se conecta implementando `TokenCounter`.

## ACO

$$puntuación = 0{,}7·relevancia + 0{,}1·calidad + 0{,}1·densidad - 0{,}5·redundancia$$

- **Relevancia**: media de BM25 (dividido por su máximo) y del coseno TF-IDF, entre 0 y 1.
- **Calidad**: la del documento Silver.
- **Densidad**: términos distintos por token.
- **Redundancia**: mayor Jaccard de términos con algo ya elegido.

Se elige de forma voraz por **ganancia por token** y se compara con el mejor fragmento suelto. Los
pesos se fijaron antes de evaluar.

## Comparación

Las 36 consultas etiquetadas de la Fase 8. «Cubre»: el contexto incluye la sección correcta.
«Respuesta»: parte de los tokens que pertenece a esa sección. «Redundancia»: Jaccard medio entre
los fragmentos elegidos.

**Una página** (la que contiene la respuesta; mediana 3.371 tokens limpios):

| Presupuesto | Método | Cubre | Respuesta | Redundancia |
|---|---|---|---|---|
| 400 | Primeros N tokens | 0,194 | 0,126 | 0,096 |
| | Más relevantes | 0,750 | 0,620 | 0,197 |
| | MMR | 0,750 | **0,642** | 0,100 |
| | Mochila | 0,750 | 0,524 | 0,160 |
| | ACO | 0,722 | 0,496 | **0,077** |
| 800 | Más relevantes | 0,833 | **0,624** | 0,116 |
| | MMR | 0,833 | 0,583 | 0,085 |
| | Mochila | **0,861** | 0,533 | 0,112 |
| | ACO | 0,833 | 0,524 | **0,076** |

**Colección de 15 páginas** (los primeros N tokens casi nunca contienen la respuesta):

| Presupuesto | Método | Cubre | Respuesta | Redundancia |
|---|---|---|---|---|
| 400 | Más relevantes | 0,694 | **0,521** | 0,179 |
| | MMR | 0,694 | 0,515 | 0,081 |
| | ACO | **0,722** | 0,387 | **0,060** |
| 800 | Más relevantes | 0,750 | **0,510** | 0,114 |
| | MMR | 0,750 | 0,471 | 0,078 |
| | ACO | 0,750 | 0,328 | **0,056** |

**Documento completo**: cubre siempre, pero la mediana es 3.371 tokens y el máximo 24.832; con
4 a 8 veces menos tokens, las selecciones cubren el 72–86 %.

Cada consulta vale 0,028 de cobertura: una diferencia de una consulta no es significativa.

**Sensibilidad** (colección, 400 tokens; los valores por defecto no se cambiaron con ella): subir
la penalización de redundancia la reduce de 0,159 a 0,042 sin cambiar la cobertura (0,722); dar
0,3 a la calidad baja la cobertura a 0,64–0,67.

## Por qué no mejora

- La cobertura depende de la relevancia, y todos los métodos usan la misma.
- Dividir por tokens favorece fragmentos cortos de relevancia media frente al largo correcto.
- Calidad y densidad son del documento o genéricas, no de la pregunta: añaden ruido.
- La redundancia baja sí es una ventaja si el LLM pierde con repeticiones, pero eso no se midió.

## Trabajos previos

Revisión desde conocimiento previo, sin búsqueda bibliográfica nueva:

| Trabajo | Relación con ACO |
|---|---|
| Carbonell y Goldstein (1998), *MMR* | Relevancia menos redundancia: es el núcleo de ACO |
| Lin y Bilmes (2010), resumen con presupuesto y funciones submodulares | Selección voraz por ganancia por coste y comparación con el mejor elemento: ACO la usa tal cual |
| McDonald (2007), resumen como mochila | Base de la variante `knapsack` |
| Jiang et al. (2023), *LLMLingua* | Comprime a nivel de token con un modelo pequeño; ACO no usa modelos |
| Xu et al. (2023), *RECOMP* | Resume o extrae con modelos entrenados |
| Liu et al. (2023), *Lost in the Middle* | El orden del contexto importa; aquí se mantiene el del documento |

ACO **no es un método nuevo**: combina MMR con la selección de Lin y Bilmes y añade calidad y
densidad, que no aportaron en esta prueba.

## Lo que falta para cerrar la pregunta

- Medir la **calidad de las respuestas de un LLM**: necesita una clave de API y un modelo elegido.
- Tokens exactos del modelo elegido.
- Más consultas y otro autor para las etiquetas.

## Incidente

Un *segmentation fault* en la primera ejecución de la evaluación, con 0,7 GB de RAM libres. No se
reprodujo en tres ejecuciones posteriores, con 2,8 GB libres. Causa no confirmada.
