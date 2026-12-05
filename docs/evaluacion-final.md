# Evaluación final

Fecha: 2026-12-04 (hora local). Versión 1.0.0.

## Estado de las pruebas

| Suite | Resultado | Cuándo se ejecutó por última vez |
|---|---|---|
| Unitarias | 364 superadas | Fase 15 |
| PostgreSQL real (base temporal) | 25 superadas | Fase 14 |
| Integración con Lightpanda | 16 superadas | Tras la Fase 15, con la versión 1.0.0 |
| Mutaciones (código roto a propósito) | 27 de 29 detectadas; las 2 que sobrevivieron dieron pruebas nuevas | Fases 4, 5, 7, 8 y 9 |
| Carga con Locust | 0 fallos con 50 usuarios | Fase 14 |

Las pruebas de Lightpanda se repitieron con la versión final, después de reparar Docker (ver
«Incidentes»).

## Criterios de éxito

| # | Criterio | Estado | Evidencia y límites |
|---|---|---|---|
| 1 | Extraer varios tipos de páginas compatibles | Cumplido | 10 sitios reales, páginas generadas por JavaScript, errores controlados. Sin PDF ni iframes ([Fase 1](fase-1.md)) |
| 2 | Conservar la información original | Cumplido | Bytes exactos con SHA-256 verificado en cada lectura ([Fase 2](fase-2.md)) |
| 3 | Limpiar y estructurar documentos | Cumplido | Reglas configurables y auditables; revisado en 7 páginas, sin corpus etiquetado ([Fase 3](fase-3.md)) |
| 4 | Comparar Pandas y Polars con métricas reales | Cumplido | 256 mediciones equivalentes hasta 1 M registros; 5 M omitido por memoria ([Fase 5](fase-5.md)) |
| 5 | Detectar contenido duplicado | Cumplido | Precisión y recuperación 1,0 en 5.000 documentos sintéticos; 63 veces más rápido ([Fase 7](fase-7.md)) |
| 6 | Recuperar información relevante con algoritmos | Parcial | Literal: acierto@1 100 %. Paráfrasis: 25 %. Otro idioma: 50 % ([Fase 8](fase-8.md)) |
| 7 | Reducir tokens sin perder información necesaria | Parcial | −96 % frente al HTML; el contexto contiene la respuesta en el 72–86 % de las preguntas. Sin medir respuestas de un LLM ([Fase 9](fase-9.md)) |
| 8 | Construir datasets trazables | Cumplido | Versiones inmutables, origen por registro, división sin contaminación ([Fase 13](fase-13.md)) |
| 9 | Almacenar y consultar en PostgreSQL | Cumplido | Migraciones 0001 y 0002, sincronización desde archivos ([Fase 6](fase-6.md), [Fase 10](fase-10.md)) |
| 10 | Visualizar métricas en un dashboard | Cumplido | Cinco pantallas revisadas en escritorio y móvil ([Fase 12](fase-12.md)) |
| 11 | Reconstruir el entorno en otra computadora | Cumplido, sin probar en la laptop | Instalación limpia y pruebas en un entorno nuevo; PostgreSQL con Docker y migraciones |
| 12 | Demostrar ventajas y limitaciones de los algoritmos | Cumplido | Incluye resultados negativos: ACO sin mejora, SimHash con recuperación del 47 % |

## Resultados negativos o inesperados

- **ACO no mejora** a MMR ni a «más relevantes». Queda como experimental; el método por defecto es MMR.
- **SimHash a 3 bits** encuentra menos de la mitad de los casi duplicados.
- **El híbrido BM25 + TF-IDF** no supera a BM25: ambos fallan en las mismas preguntas.
- **Trafilatura** recortó demasiado las páginas de listado; se mantuvo el extractor propio.
- **Windows** pasaba los procesos a los núcleos lentos y sesgaba el benchmark contra Pandas;
  se corrigió antes de publicar resultados.

## Incidentes sin causa confirmada

- Una diferencia en `write_csv` con 1 M filas (Fase 5) y un *segmentation fault* (Fase 9), ambos con
  poca memoria libre y sin reproducirse después. Si vuelven a aparecer fallos aleatorios, conviene
  revisar la estabilidad del equipo (por ejemplo, actualizar la BIOS y el microcódigo de la CPU).
  Es una hipótesis, no un diagnóstico.
- **Docker no arrancaba** tras un apagado brusco del equipo: el diario del disco de datos de Docker
  (`docker_data.vhdx`, ext4) tenía bloques corruptos. Se copió el disco como respaldo (SHA-256
  verificado), se reparó con `e2fsck` y una segunda pasada lo dio por limpio. Todos los contenedores
  y la base del proyecto (17 documentos, 1.124 bloques) se conservaron; después se aplicó la
  migración 0002. Lección: apagar Windows de forma normal; un corte durante una escritura puede
  dañar los discos virtuales de WSL.

## Pendiente

| Tarea | Por qué no está hecha |
|---|---|
| Evaluar el módulo LLM con Claude | Implementado y probado con un cliente falso ([Módulo LLM](llm.md)); la evaluación real cuesta dinero y espera aprobación |
| Embeddings locales | Mejorarían paráfrasis e idiomas; necesitan más de 1 GB de RAM |
| Benchmark de 5 M registros | Necesita unos 8,5 GB libres |
| Recrear Lightpanda con `--block-private-networks` | Requiere modificar un contenedor existente |
| Corpus etiquetado por otra persona | Las 36 preguntas las etiquetó el autor |

## Tecnologías futuras

Ninguna de la lista (Go, Kafka, Redis, Spark, Airflow, MinIO, Iceberg, Kubernetes, bases
vectoriales, fine-tuning) es necesaria hoy. La primera señal medible sería **Redis**: hace falta
cuando haya más de un proceso de servidor (límite de peticiones, trabajos e índice de duplicados).
Después, una **base vectorial** si se activan los embeddings con colecciones grandes.
