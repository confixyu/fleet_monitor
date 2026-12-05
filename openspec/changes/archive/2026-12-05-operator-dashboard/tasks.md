# Tasks

> Las rutas del backend son relativas a `services/backend/`. En cada tarea se escribe primero la prueba y se ve fallar por una aserción (AUD-011). Ninguna tarea supera las 300 líneas de cambio.

## 1. Sesión compartida y base de datos

- [x] 1.1 `fleet.shared.security`: `SessionTokenIssuer` y `SessionTokenVerifier` (EdDSA, `aud=fleet-dashboard`, `iss` y `exp`). Pruebas en `tests/unit/shared/test_session_tokens.py`:
  - un token emitido se verifica;
  - se rechazan un token vencido, uno con otra audiencia, el token de un dispositivo, `alg=none` y uno firmado con otra clave (B1).

  Verificar con `make test`.
- [x] 1.2 Migración nueva `infra/db/migrations/versions/0005_auth_and_fleet_api.py`: esquema `auth`, `auth.operators` y rol `fleet_api` con `SELECT` mínimo y `statement_timeout` de 5 s. Añadir el rol a `bootstrap_roles.py`, la semilla del operador con Argon2id (falla con un mensaje claro si la contraseña está vacía), `fleet_api_password` en `make db-secrets` y `argon2-cffi` en el *target* `migrator`. Pruebas de integración en `test_migrations.py` y `test_seeds.py`:
  - el hash empieza por `$argon2id$`;
  - `fleet_api` no puede escribir;
  - existe el `statement_timeout`;
  - `downgrade 0004`.

  Verificar con `make test-integration`.

## 2. `fleet_api`: dominio y aplicación

- [x] 2.1 Dominio (`Principal`, `OperatorId`, `VehicleView`, `AlertView`) y casos de uso `Login`, `ListVehicles` y `ListOpenAlerts`, con sus puertos y *fakes*. Pruebas: el login correcto emite una sesión, y los errores de correo y de contraseña dan el mismo resultado. Verificar con `make test` y `make lint-imports`.
- [x] 2.2 `LiveFleetFeed` en `application`. Pruebas con reloj falso en `tests/unit/fleet_api/test_live_fleet_feed.py`:
  - 500 cambios de 100 vehículos en 1 s producen un solo lote con 100 vehículos en su último estado;
  - los duplicados por `event_id` y `alert_id` se aplican una vez;
  - las alertas salen de inmediato;
  - una conexión lenta conserva el último estado.

  Verificar con `make test`.

## 3. `fleet_api`: infraestructura, HTTP y SSE

- [x] 3.1 Infraestructura: repositorios asyncpg (rol `fleet_api`), hasher Argon2id, emisor de sesión y consumidor de Kafka (grupo propio, `latest`, sin commits) que alimenta el *feed*. Pruebas de integración en `tests/integration/test_fleet_api_read.py`:
  - vehículos y alertas desde la base de datos;
  - el consumidor entrega al *feed* los eventos publicados en los dos tópicos.

  Verificar con `make test-integration`.
- [x] 3.2 Rutas `auth` (login, logout y `me`), `vehicles`, `alerts`, `stream` (SSE con `snapshot`, `vehicles.updated`, `alert.created` y `heartbeat` cada 15 s) y `health`. Incluye la dependencia de sesión, la verificación de `Origin`, el límite de 5 logins por minuto y IP, `problem+json` y las cabeceras. Pruebas de API con *fakes* en `tests/unit/fleet_api/test_api.py`:
  - B1: sin cookie → 401 en `/v1/vehicles` y en `/v1/stream`;
  - B1: un token de dispositivo como cookie → 401;
  - B7: login desde otro origen → 403, sin cabeceras CORS;
  - B8: el sexto login → 429; el mismo cuerpo para correo inexistente y contraseña errónea;
  - B5: excepción → 500 genérico;
  - B6: cabeceras presentes;
  - `limit` fuera de rango → 422;
  - atributos de la cookie;
  - primer evento SSE `snapshot`.

  Prueba de contrato de la forma de `VehicleView` y `AlertView`. Verificar con `make test`.
- [x] 3.3 `fleet_api/bootstrap.py`: `lifespan` con el *pool*, el consumidor, el *feed* y el cierre ordenado con tope de tiempo. Prueba de logs (D5): sin coordenadas, cookies ni tokens. Verificar con `make check`.

## 4. Dashboard

- [x] 4.1 Instalar `pnpm` 12.26.0 de forma global y crear `apps/dashboard` con las dependencias aprobadas en sus versiones exactas. Incluye `tsconfig` estricto, ESLint (`react/no-danger` como error, sin `any`), Vitest con jsdom y los *scripts* `lint`, `typecheck`, `test` y `build`. Verificar con `make dashboard-test` en verde con una prueba de humo.
- [x] 4.2 `store/` y `realtime/`: reductores puros para `snapshot`, `vehicles.updated` y `alert.created` (alertas deduplicadas por `id`), y `useFleetStream` con el estado de la conexión. Pruebas de reductores y del *hook* con un `EventSource` falso: conectado, reconectando y caído. Verificar con `make dashboard-test`.
- [x] 4.3 `features/auth` (login y logout, `credentials: "include"` solo con rutas relativas), `features/map` (MapLibre, capa GeoJSON por estado y atribución de OSM) y `features/alerts` (texto, nunca HTML). Pruebas:
  - F2: una alerta con `<img onerror>` se muestra como texto;
  - F1: no se escribe nada en `localStorage` ni en `sessionStorage`;
  - el indicador de conexión;
  - el login.

  Verificar con `make dashboard-test`.

## 5. Contenedores y entorno

- [x] 5.1 `apps/dashboard/Dockerfile` (compilación con node y `pnpm`, nginx 1.27-alpine no root en el puerto 8080) y su configuración de nginx (proxy de `/v1/` con `proxy_buffering off` y cabeceras). En `infra/docker-compose.yml`, los servicios `fleet-api` y `dashboard` (`127.0.0.1:8080`) con secretos por contenedor. Actualizar `.env.example`. Verificar:
  - `make up` y `make ps` con todo `healthy`;
  - `curl` sin cookie a `http://127.0.0.1:8080/v1/vehicles` → 401;
  - las cabeceras de nginx presentes.

## 6. Verificación final

- [x] 6.1 Ejecutar y mostrar `make check`, `make test-integration`, `make dashboard-test` y `openspec validate operator-dashboard --strict`, todo en verde.
- [x] 6.2 Escenarios manuales con el sistema levantado y `make load` (`STOP_ALERT_MINUTES=2`, `STOPPED_SHARE=0.1`):
  - inicio de sesión correcto, sin tokens en el almacenamiento;
  - flota moviéndose en el mapa;
  - alerta nueva en menos de 3 s;
  - con `fleet-api` detenido, el indicador pasa a "reconectando" y vuelve.

  Registrar los resultados en `verification.md`.

## Workflow follow-up

- `/review` en una sola ronda: `architecture-guardian` (Opus), y `security-reviewer` y `streaming-resilience-reviewer` (Sonnet). Se corrigen los hallazgos bloqueantes y mayores, y los menores quedan como deuda en `review.md`.
- `/audit-entry` para cada defecto de la IA, `/openspec-archive-change` y un solo commit.
