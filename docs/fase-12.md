# Fase 12 — Dashboard

Fecha: 2026-12-04 (hora local). Unitarias: **326 superadas**, 17 del panel.
Revisado en el navegador con datos reales, en escritorio (1.400 px) y móvil (375 px).

Abre <http://localhost:8000/ui> con el servidor en marcha.

| Pantalla | Qué permite |
|---|---|
| Extraer | Varias URL a la vez, estado de Lightpanda, limpieza opcional, documentos recientes |
| Medallion | Un documento en las tres capas, con la franja de tokens por capa |
| Contexto | Pregunta, presupuesto, método y alcance; muestra reducción, referencias y contexto |
| Analítica | Totales, dominios, respuestas HTTP, errores de extracción (con base de datos) |
| Benchmark | Gráficos y tabla de tiempo y memoria por motor; lanza mediciones de hasta 100.000 registros |

El Dataset Builder llega con la Fase 13.

## Diseño

- Fondo grafito y una paleta que codifica información: bronce, plata y oro son las capas; cada
  motor tiene un color fijo en todos los gráficos.
- IBM Plex Sans con cifras tabulares; monoespaciada solo para HTML y código.
- Navegación en el orden del flujo de datos. Números en formato español.

## Seguridad

- El HTML extraído se muestra como texto escapado; una prueba inyecta `<script>` en título y cuerpo.
- Política CSP: scripts solo propios y de `cdn.jsdelivr.net`; sin JavaScript en línea (una prueba
  lo comprueba en todas las plantillas).
- Los datos de gráficos se escapan para no poder cerrar la etiqueta `<script>`.
- Las acciones exigen una cabecera que solo envía el panel y rechazan otros orígenes: una web ajena
  no puede lanzar extracciones desde el navegador del usuario.
- HTMX configurado sin `eval` ni ejecución de scripts recibidos.

## Defectos hallados al revisarlo

- La propia política CSP bloqueaba los `onchange` en línea: cambiar de documento no hacía nada.
- La barra «HTML original» casi no se distinguía del fondo.
- Faltaba `python-multipart`, necesario para los formularios.

## Limitaciones

- Tailwind, HTMX, Chart.js y las tipografías se cargan desde CDN con versión fija: sin Internet,
  el panel funciona pero sin estilos de Tailwind ni gráficos.
- Sin autenticación: el panel es para uso local.
