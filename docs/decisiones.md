# Registro de decisiones

**D1. Una conexión CDP por página.** Lightpanda no admite más. Un semáforo limita a
`MAX_CONCURRENT_PAGES` (5).

**D2. El navegador no accede a la red; todo pasa por `SafeFetcher`.** Lightpanda sigue
redirecciones sin avisar y alcanza el anfitrión, así que validar solo la URL inicial no protege.
`SafeFetcher` valida la IP al conectar, lo que evita también DNS rebinding.
Coste: subpeticiones sin cookies y solo GET/HEAD; algunas SPA no cargarán completas.

**D3. WebSocket, WebRTC y Workers se deshabilitan por script.** Es defensa en profundidad, no
aislamiento. Recomendado y pendiente de autorización: recrear Lightpanda con
`--block-private-networks`.

**D4. Recursos de más de 740 000 bytes no se envían por CDP.** Un script se omite
(`oversized_subrequest`); un documento se analiza sin ejecutar JS (`not_rendered_cdp_limit`).
Alternativa: `--cdp-max-message-size`, que requiere recrear el contenedor.

**D5. ProactorEventLoop en Windows.** Playwright necesita subprocesos y `uvicorn --reload` usa
otro loop. Psycopg asíncrono no admite Proactor: en la Fase 6 se usará SQLAlchemy síncrono en hilos.

**D6. Selectolax como único parser por ahora.** BeautifulSoup y Trafilatura se evaluarán en la
Fase 3, cuando haya limpieza que comparar.

**D7. robots.txt inalcanzable o 5xx implica no acceder** (RFC 9309).

**D8. Certificados: certifi más el almacén del sistema.** El de Windows no validaba example.com.

**D9. El parsing va en un hilo.** No bloquea el event loop; para CPU sostenida se medirá un
pool de procesos.

## Dependencias

| Dependencia | Motivo |
|---|---|
| fastapi, uvicorn | API REST y servidor |
| pydantic, pydantic-settings | Esquemas y configuración |
| playwright | Cliente CDP |
| httpx, httpcore, certifi | Descarga con control de conexión y TLS |
| selectolax | Parser HTML |
