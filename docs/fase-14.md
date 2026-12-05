# Fase 14 — Seguridad y pruebas de carga

Fecha: 2026-12-04 (hora local). Unitarias: **364 superadas** (19 de seguridad). PostgreSQL: **25**.
Las 17 de integración con Lightpanda no se ejecutaron en esta fase: Docker estaba cerrado.

## Seguridad: estado de cada requisito

| Requisito | Cómo | Fase |
|---|---|---|
| Validación estricta de URL | Esquema, host, puerto, sin credenciales ni caracteres de control | 1 |
| SSRF y destinos privados | IP pública comprobada al conectar; todo el tráfico del navegador pasa por el motor | 1 |
| Redirecciones | Cada salto se valida; JavaScript tampoco puede navegar a la red interna | 1 |
| DNS rebinding | La IP validada es la que se usa; sin segunda resolución | 1 |
| Tamaño y tiempo | Límites de documento, subpeticiones, CDP y de cada petición a la API (413) | 1, 14 |
| Límite de peticiones | Cubo de fichas por cliente; más estricto en extraer, medir y crear datasets (429) | 14 |
| Concurrencia | Semáforos de páginas y de trabajos en segundo plano | 1, 11 |
| SQL parametrizado | SQLAlchemy; una prueba rechaza SQL construido con formato de cadenas | 6, 14 |
| Credenciales | `SecretStr`, `.env` ignorado por Git, errores sin URL de conexión | 6 |
| Logs | Redacción de usuario:clave, query, `Bearer`, `password=`, `api_key`, claves `sk-` | 1, 14 |
| HTML en el panel | Escapado, CSP, sin JavaScript en línea, datos de gráficos escapados | 12 |
| CSRF | El panel exige su cabecera; la API rechaza JSON enviado como `text/plain` | 12, 14 |
| Prompt injection | Detección heurística por fragmento, cabeceras falsas neutralizadas, aviso en la respuesta | 14 |
| Código ajeno | Solo se ejecuta dentro de Lightpanda; WebSocket y Workers deshabilitados | 1 |
| robots.txt y accesos | Se respeta; sin evasión de CAPTCHA ni autenticación | 1 |

**Prompt injection**: `/optimize-context` devuelve `injection_flags` por referencia y el total en
`injection_warnings`. Detecta frases en inglés y español («ignore previous instructions», «ignora las
instrucciones»), marcadores de rol, petición del prompt, exfiltración y caracteres invisibles. El
contenido no se borra: puede ser legítimo. Es una heurística; la defensa principal sigue siendo
tratar el contexto como datos.

## Pruebas de carga

Locust con 10 y 50 usuarios durante 60 s: búsqueda, contexto (sin guardar), listados, analítica y
salud, sobre la documentación de PostgreSQL (17 documentos). Mismo equipo para cliente y servidor;
límite de peticiones desactivado para la prueba. Datos en [carga/](benchmarks/carga/).

| | Antes | Después |
|---|---|---|
| 10 usuarios: `/optimize-context`, mediana | 2.700 ms | 85 ms |
| 10 usuarios: peticiones/s | 7,4 | 15,9 |
| 50 usuarios: peticiones/s | 7,3 | 52,4 |
| 50 usuarios: mediana global | 3.800 ms | 280 ms |
| 50 usuarios: p95 global | — | 820 ms |
| Fallos | 0 | 0 |

**Causa del cuello de botella**: cada contexto volvía a leer y analizar los 17 HTML originales para
contar tokens por etapa, y reconstruía el índice. Como Silver es inmutable, ahora se reutilizan
documentos, recuentos y los 8 índices más recientes.

Con 10 usuarios, las peticiones/s están limitadas por la espera simulada de cada usuario (0,2–1 s),
no por el servidor.

## Hallazgos

- Locust no registraba peticiones: una tarea se llamaba `context`, nombre que Locust usa
  internamente. Se renombraron las tareas.
- Locust se ejecuta con Python 3.11 en un entorno aparte; el servidor, con 3.14.

## Limitaciones

- Una sola máquina y un solo proceso de servidor.
- El límite de peticiones vive en memoria: con varios procesos haría falta Redis.
- La detección de prompt injection es heurística y solo en inglés y español.
