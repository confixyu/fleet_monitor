# Verification

Verificación con el sistema levantado (`make up`, OrbStack) el 2026-12-05.

## Comprobaciones automáticas

| Comprobación | Resultado |
|---|---|
| `make check` | 624 pruebas, `mypy --strict` sin errores, 5 contratos de `import-linter` cumplidos, `spec-check` sin avisos |
| `make test-integration` | 138 pasadas |
| `make dashboard-test` | ESLint y `tsc` limpios, 33 pruebas |
| `openspec validate operator-dashboard --strict` | Válido |

## Tarea 5.1: contenedores

| Comprobación | Resultado |
|---|---|
| `make up` y `make ps` | Todos los servicios `healthy`; solo se publican `127.0.0.1:8080` (dashboard) y `127.0.0.1:8001` (ingesta) |
| Sin cookie: `/v1/vehicles`, `/v1/alerts`, `/v1/stream`, `/v1/auth/me` | `401` en los cuatro (B1) |
| Login con `Origin: https://evil.example` | `403` (B7) |
| Login con contraseña errónea | `401` `problem+json` genérico, sin traza (B5, B8) |
| Cabeceras de nginx | `nosniff`, `Referrer-Policy`, `X-Frame-Options: DENY`, `Permissions-Policy` (B6) |
| Operador semilla | `auth.operators` con hash `$argon2id$` |

## Tarea 6.2: escenarios manuales

Con `STOP_ALERT_MINUTES=2` (variable de la terminal, sin tocar `.env`) y `make load` de 200 vehículos durante 10 minutos:

| Escenario | Resultado |
|---|---|
| Inicio de sesión en `http://localhost:8080` | Correcto; indicador "Conectado" |
| Alertas en tiempo real | Llegan al panel sin recargar, una por vehículo detenido, con placa, zona y hora |
| Base de datos tras la carga | 180 `moving` y 20 `stopped` (10 %); 20 alertas; 0 detenciones con más de una alerta; 0 puntos duplicados por `event_id` |
| Flota en el mapa | Al iniciar una carga, los vehículos pasan de gris (`offline`) a verde (`moving`) y se desplazan; los detenidos cambian a naranja (`stopped`) |
| `fleet-api` detenido | El indicador pasa a "Reconectando"; al levantarlo vuelve a "Conectado" sin recargar, con mapa y alertas restaurados |

## Defectos encontrados y corregidos durante la verificación

- **Teselas de OpenStreetMap bloqueadas (403 "Access blocked").** `Referrer-Policy: no-referrer` en nginx hacía que el navegador no enviara `Referer`, y la política de teselas de OSM bloquea esas peticiones. Corrección: el documento usa `strict-origin-when-cross-origin`, que envía solo el origen, nunca la ruta (`apps/dashboard/nginx.conf`; decisión 6 de `design.md`). Las respuestas de la API mantienen `no-referrer`.
- **Los vehículos no se dibujaban ("Worker failed to load").** MapLibre 6 busca su *worker* junto a su propio módulo, un archivo que Vite no emite, así que la capa GeoJSON nunca se procesaba. Corrección: `maplibre-gl-worker.mjs` se importa como asset con `?url` y se pasa a `setWorkerUrl` (`mapLibreAdapter.ts`). Además, el `mime.types` de nginx no tenía `.mjs` y servía el *worker* como `application/octet-stream`, que el navegador rechaza para módulos. Corrección: `types { text/javascript mjs; }` en `nginx.conf`.
- Las pruebas automáticas no detectaron ninguno de los dos defectos, porque usan un adaptador de mapa falso sin WebGL ni red.

## Limitaciones

- Con el puerto publicado, el NAT de Docker hace que todos los clientes compartan el cupo de 5 logins por minuto (deuda D2 de `review.md`).
- En las respuestas de `/v1/*` llegan dos cabeceras `Referrer-Policy` (la de `fleet-api` y la de nginx); es inocuo en respuestas JSON.
