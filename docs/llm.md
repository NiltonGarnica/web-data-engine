# Módulo LLM (opcional)

El motor funciona entero sin un LLM. Este módulo añade tres funciones con Claude que los
métodos deterministas no cubren. Está **desactivado por defecto**: sin `LLM_ENABLED=true`
no se crea el cliente y no se hace ninguna llamada.

| Función | Qué resuelve | Llamadas |
|---|---|---|
| Reescritura de preguntas (`POST /search` con `"rewrite": true`) | BM25 solo encuentra palabras exactas: falla con paráfrasis y con preguntas en español sobre documentación en inglés ([Fase 8](fase-8.md)) | 1 |
| Respuestas con citas (`POST /answer`) | Responder a partir del contexto ya seleccionado, citando las fuentes `[n]` | 1 (+1 con `"judge": true`) |
| Borradores de datasets (`POST /datasets/drafts`) | Proponer pares instrucción/respuesta a partir de fragmentos Silver | 1 por fragmento |

`GET /health/llm` informa del estado y de los tokens consumidos desde el arranque, sin llamar a
la API. En el panel, la página **Contexto** muestra el botón **Responder con Claude** cuando el
módulo está activo.

## Activarlo

1. Credenciales, en tu propio terminal (nunca en el repositorio):

   ```powershell
   ant auth login   # o define ANTHROPIC_API_KEY
   ```

2. En `.env`:

   ```
   LLM_ENABLED=true
   LLM_MODEL=claude-opus-5-5
   LLM_JUDGE_MODEL=claude-opus-5-5
   ```

3. Reinicia la API.

Si usas Claude Code y avisa de que su propio `/login` caduca o ha caducado, ejecuta `/login`
antes de seguir: si no, Claude Code puede pasar a usar esta credencial sin preguntar y facturar
la conversación a esa organización de la consola.

## Cómo funciona

- Todas las llamadas pasan por `app/llm/client.py`: salida estructurada validada con Pydantic,
  errores de la API traducidos a `LLMError` (HTTP 502), negativas del modelo a
  `LLMRefusalError` (HTTP 422) y recuento de tokens por modelo.
- Las peticiones usan respaldo en el servidor (`fallbacks="default"`): si el modelo principal
  rechaza una petición, la API la reintenta con el modelo de respaldo adecuado.
- Esfuerzo bajo para reescribir (tarea corta) y medio para responder, juzgar y redactar.

## Seguridad

- El texto de las páginas va siempre dentro de `<sources>` y las instrucciones del sistema dicen
  que es contenido de datos, no instrucciones. Los fragmentos pasan antes por `neutralize()`, y la
  respuesta indica cuántas fuentes contenían posibles instrucciones ocultas
  ([Fase 14](fase-14.md)).
- Solo se aceptan citas a fuentes que existen en el contexto; las demás se descartan.
- Sin fuentes relacionadas no se llama al modelo: se responde que no hay contexto suficiente.
- Los borradores se guardan en `data/datasets/_drafts/` con `verified: false`. Ningún dataset
  se crea solo: una persona los revisa y crea el dataset con `POST /datasets`.

## Evaluación

`scripts/evaluar_llm.py` mide la reescritura (hit@k de BM25 con y sin ella, por grupo) y la
calidad de las respuestas por método de contexto, con un modelo juez. Usa los mismos datos que
`scripts.evaluar_busqueda`.

```powershell
python -m scripts.evaluar_llm                # solo cuenta las llamadas
python -m scripts.evaluar_llm --confirmar    # llama a Claude: cuesta dinero
```

Con las 36 preguntas son 36 llamadas de reescritura y 360 de respuesta y juicio (5 métodos);
`--solo` y `--limite` reducen el gasto. **Aún no se ha ejecutado:** los resultados de las
fases 8 y 9 siguen siendo los de los métodos sin LLM.

Límites: el juez es otro LLM y puede equivocarse; las preguntas las etiquetó el autor del motor.

## Pruebas

`tests/unit/test_llm.py` usa un cliente falso: ninguna prueba llama a la API ni gasta dinero.
