# Proposal

## Why

La prueba pide un **dashboard reactivo**: una SPA que consuma los datos procesados por SSE y muestre un mapa y alertas en tiempo real. El chat llega en el change `operational-agent`. Hoy el estado de la flota y las alertas existen en la base de datos y en Kafka, pero nada los muestra.

Es el change 3 del orden de entrega (`docs/01-problem/requirements.md` §6). Implementa:
- **Requisitos:** RF-20, RF-21, RF-22, RF-23 (solo vehículos y alertas), RF-24 y RNF-02.
- **Controles:** B7, B8, F1, F2 y F4, más B1, B5, B6 y `/health` para el servicio nuevo.
- **Decisiones que aplica:** ADR-006 (SSE), ADR-009 (React y nginx en el mismo origen) y ADR-017 (sesión en cookie).

## What Changes

- **`fleet-api` (nuevo servicio):**
  - **Login simple:** `POST /v1/auth/login` con el operador semilla. Contraseña con Argon2id, límite de intentos por IP y cookie de sesión `HttpOnly`, `Secure` y `SameSite=Strict` firmada con la clave de sesiones. Además `POST /v1/auth/logout` y `GET /v1/auth/me`.
  - **Lectura mínima:** `GET /v1/vehicles` y `GET /v1/alerts` (abiertas), desde `fleet.vehicle_state` y `fleet.alerts`.
  - **Tiempo real:** `GET /v1/stream` (SSE) con `snapshot` al conectar, `vehicles.updated` agregado como máximo una vez por segundo, `alert.created` inmediato y `heartbeat` cada 15 s. Consume `vehicle.state-changed.v1` y `alerts.v1` y deduplica por `event_id` / `alert_id`.
  - **Seguridad de todos sus endpoints:** errores `problem+json` sin trazas, cabeceras de seguridad y `/health`.
- **Base de datos:** migración nueva con el esquema `auth`, la tabla `auth.operators` y el rol `fleet_api` (solo lectura, `statement_timeout` de 5 s). La semilla del operador sale de `SEED_OPERATOR_EMAIL` y de la contraseña en `secrets/`.
- **`apps/dashboard` (nuevo):**
  - SPA en React y TypeScript con Vite.
  - Pantalla de login.
  - Mapa MapLibre con los vehículos coloreados por estado.
  - Panel de alertas en vivo.
  - Indicador de conexión: conectado, reconectando o caído.
  - Se sirve con nginx en el mismo origen y con proxy de `/v1/*` hacia `fleet-api`.
- **Compose:** servicios `fleet-api` y `dashboard`, este último en `127.0.0.1:8080`.

**Fuera de alcance:**
- El chat y el agente (change 4).
- `GET /v1/vehicles/stopped`, `/zones`, `/track` y `/fleet/summary` (los que necesite el agente llegan en el change 4).
- Las zonas dibujadas en el mapa.
- La gestión de usuarios.
- El workflow `dashboard-ci` (la prueba solo pide CI/CD para el móvil).
- La CSP estricta (F3 es Should).

**Riesgos y casos borde:**
- **Rendimiento:** muchos cambios por segundo saturarían el navegador; se agregan una vez por segundo (ADR-006).
- **Duplicados:** los eventos son al menos una vez; se deduplican por identificador.
- **Reconexión:** la SSE reenvía el `snapshot`.
- **Seguridad:**
  - Sin cookie, el SSE responde 401.
  - Ningún token en la URL ni en `localStorage` (F1).
  - Nada de `dangerouslySetInnerHTML` (F2).
  - El login no revela si el correo existe.
  - Los datos de la API no se registran en logs.
- **Cookie `Secure` en local:** `http://localhost` cuenta como contexto seguro en Chrome y Firefox.

**Revisores:** `architecture-guardian` siempre, `security-reviewer` (login, sesión, API, nginx y Docker) y `streaming-resilience-reviewer` (consumidor Kafka del SSE).

**Dependencias nuevas, que requieren tu aprobación:**
- **Backend:** ninguna; se usan `argon2-cffi`, `pyjwt` y `aiokafka`, ya aprobadas.
- **Dashboard (npm), ejecución:** `react` y `react-dom` 19.3.1 (UI), `maplibre-gl` 6.21.0 (mapa WebGL, ADR-009), `@tanstack/react-query` 5.108.5 (datos REST) y `zustand` 5.1.0 (estado en vivo).
- **Dashboard (npm), desarrollo:** `vite` 8.4.1 y `@vitejs/plugin-react` 6.3.1 (build), `typescript` 6.0.3 (tipos; no la 7, que typescript-eslint aún no admite), `@types/react` 19.3.3 y `@types/react-dom` 19.3.0, `vitest` 5.1.2, `@testing-library/react` 16.3.3, `@testing-library/jest-dom` 8.0.0 y `jsdom` 31.0.1 (pruebas), y `eslint` 9.39.5, `typescript-eslint` 8.74.0, `eslint-plugin-react` 7.37.5 (regla `react/no-danger`, F2) y `eslint-plugin-react-hooks` 7.1.1 (lint; ESLint 9 porque eslint-plugin-react no admite la 10).
- **Herramientas:** `pnpm` 12.26.0, instalado de forma global con npm.
- **Imagen:** `nginx` con versión fijada (`1.27-alpine`, ya presente en local).

## Capabilities

### New Capabilities

- `operator-access`: inicio y cierre de sesión del operador y verificación de la sesión en cada petición.
- `fleet-read-api`: consulta autenticada del estado actual de los vehículos y de las alertas abiertas.
- `fleet-live-stream`: flujo SSE autenticado con el estado de la flota y las alertas en tiempo real.
- `operator-dashboard`: la SPA del operador, con login, mapa en vivo, alertas en tiempo real y estado de la conexión.

### Modified Capabilities

(ninguna)

## Impact

- **Código:**
  - `services/backend/src/fleet/fleet_api/`, en sus 4 capas y su `bootstrap.py`.
  - `fleet.shared.security`: emisión y verificación del token de sesión.
  - `apps/dashboard/`, que es nuevo.
- **Base de datos:** una migración nueva, `0005`, con el esquema `auth`, `auth.operators`, el rol `fleet_api` y sus permisos, y la semilla del operador.
- **Infraestructura:** `infra/docker-compose.yml` (`fleet-api` y `dashboard`), `.env.example`, `Makefile` (`dashboard-test`) y `secrets/` (la contraseña del operador, generada como las demás).
- **Contratos:** se consumen `vehicle-state-changed.v1` y `alert.v1` sin cambios.
