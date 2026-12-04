# Fase 0 — Inspección del entorno

Fecha: 2026-12-03. Valores obtenidos en el equipo, no estimados.

| Componente | Resultado |
|---|---|
| Hardware | i9-14900KF, 32 hilos lógicos, 15,8 GB de RAM |
| Python | 3.14.6 (por defecto) y 3.11 |
| Git | 2.52; GitHub CLI no instalado |
| Docker | 29.1.2. Estaba apagado; se abrió con autorización |
| Lightpanda | 1.1.0-nightly.11500, `127.0.0.1:9222`. Estaba detenido; se inició con `docker start`, con autorización |
| PostgreSQL | 16.14 como **servicio de Windows** en 5432; no hay contenedor de PostgreSQL |

No se recreó, borró ni reconfiguró ningún contenedor.

## Comportamiento CDP comprobado

| Prueba | Resultado |
|---|---|
| Conectar Playwright a `ws://localhost:9222` | Funciona |
| Descubrimiento por `/json/version` | Anuncia `ws://lightpanda:9222/`, no resoluble en Windows: usar `ws://` directo |
| Segundo contexto o página en una conexión | Falla |
| Varias conexiones simultáneas | Funciona (máximo 16) |
| Estado HTTP, redirecciones, 404 | Disponibles |
| Interceptar documento, script, fetch, XHR, EventSource | Funciona |
| Interceptar redirecciones HTTP | **No**: se siguen internamente |
| Interceptar WebSocket | **No** |
| Acceso del contenedor a servicios del anfitrión | **Sí**, con `host.docker.internal` |
| Mensaje CDP mayor de 1 MB | Lightpanda cierra la conexión |

Con 15,8 GB de RAM, el benchmark de 5 millones de registros debe comprobar la memoria libre antes.
