# Design

## Context

La motivación está en `proposal.md` y el comportamiento en `specs/`.

**Estado actual:**
- El procesador mantiene `fleet.vehicle_state` y `fleet.alerts` y publica `vehicle.state-changed.v1` y `alerts.v1` con entrega al menos una vez.
- `fleet.shared.security` verifica tokens de dispositivo. `make keys` ya genera el par de claves de sesiones.
- `.env.example` ya declara `SESSION_JWT_*`, `OPERATOR_SESSION_HOURS`, `ALLOWED_ORIGIN`, `SEED_OPERATOR_EMAIL` y `SEED_OPERATOR_PASSWORD`.
- `services/backend/src/fleet/fleet_api/` y `apps/dashboard/` están vacíos.
- Las migraciones `0001`–`0004` no se tocan.

**Criterio:** alcance recortado a lo que pide la prueba (`requirements.md` §6). Fleet Operations es un **contexto de lectura** (CQRS): modelos simples, sin DDD táctico (`domain-design.md` §4).

## Goals / Non-Goals

**Goals:**
- Que el mapa y las alertas lleguen en vivo con el menor número de piezas, respetando el mismo origen, la cookie `HttpOnly` y la agregación por segundo.

**Non-Goals:**
- Escalar el SSE a varias instancias. Hay una instancia de `fleet-api`, y cada instancia tiene su propio grupo de consumidores.
- Paginación.
- Zonas en el mapa.
- Rutas que no pide la prueba.

## Decisions

### 1. Capas de `fleet_api`

| Capa | Contenido |
|---|---|
| `domain` | Value objects de lectura: `Principal`, `OperatorId`, `VehicleView`, `AlertView` |
| `application` | Casos de uso `Login`, `ListVehicles` y `ListOpenAlerts`. Puertos: `OperatorRepository`, `PasswordHasher`, `SessionIssuer`, `FleetReadRepository` y `Clock`. **`LiveFleetFeed`**, puro y probado con reloj falso: deduplica por identificador, guarda el último estado de cada vehículo y entrega como máximo un lote por segundo y conexión |
| `infrastructure` | Repositorios con asyncpg (rol `fleet_api`), hasher Argon2id, emisor de sesión EdDSA y consumidor de Kafka de los dos tópicos que alimenta `LiveFleetFeed` |
| `interfaces` | Rutas FastAPI: `auth`, `vehicles`, `alerts`, `stream` (SSE) y `health`. Dependencia de sesión, verificación de `Origin`, límite de login por IP, errores `problem+json` y cabeceras |
| `bootstrap` | Construye todo. El consumidor y el *feed* viven en el `lifespan` |

- **Middlewares:** se reutilizan el `request_id`, el formateador JSON y el filtro de claves sensibles de `fleet.shared`. Si la ingesta tiene piezas HTTP genéricas (`problem+json`, cabeceras), se copian, no se importan: un módulo no importa a otro. Si son genéricas, se mueven a `fleet.shared`.

### 2. Sesión y seguridad
- **Token de sesión:** `fleet.shared.security` gana `SessionTokenIssuer`, con la clave privada solo en `fleet-api`, y `SessionTokenVerifier`, con la clave pública. Usa `EdDSA` con `aud=fleet-dashboard`, `iss` y `exp` de `OPERATOR_SESSION_HOURS`.
- **Rechazo de otros tokens:** un token de dispositivo falla por audiencia.
- **Límite de login:** cubeta en memoria por IP, 5 intentos por minuto (ADR-017 §5), en `interfaces`.
- **CORS:** no se activa. El dashboard está en el mismo origen, así que no se envían cabeceras CORS (B7). `Origin` se verifica en el login y el logout contra `ALLOWED_ORIGIN`.

### 3. Tiempo real
- **Consumidor de Kafka:** cada instancia de `fleet-api` crea un grupo propio (`fleet-api-<uuid del proceso>`) con `auto_offset_reset=latest` y sin commits. Es una proyección efímera: lo perdido mientras estaba caído lo cubre el `snapshot`.
- **Deduplicación:** un conjunto acotado (LRU de 100.000 identificadores) de `event_id` y `alert_id`.
- **`LiveFleetFeed`:** una cola por conexión con el último `VehicleView` por vehículo. Un temporizador de 1 s vacía `vehicles.updated` por conexión, y `alert.created` sale de inmediato. Es un patrón de difusión con colas acotadas: una conexión lenta pierde estados intermedios, nunca el último.
- **Conexión:** el `snapshot` se lee de la base de datos al abrir el SSE.
- **Cálculo (AUD-001):** a 1.000 cambios/s con 5.000 vehículos, cada conexión recibe 1 mensaje/s con hasta 5.000 vehículos (unos 750 KB en el peor caso).

### 4. Base de datos (migración `0005`)
- **Esquema y tabla:** `auth` y `auth.operators`, con el DDL de `data-model.md` §2.4.
- **Rol `fleet_api`:** `NOLOGIN` hasta que `bootstrap_roles.py` le asigna contraseña. Tiene `SELECT` en `fleet.vehicle_state`, `fleet.vehicles`, `fleet.zones`, `fleet.alerts` y `auth.operators`, y `statement_timeout` de 5 s.
- **Semilla del operador:** la ejecuta `db-migrate` con `SEED_OPERATOR_EMAIL` y `SEED_OPERATOR_PASSWORD` (desde `.env`, solo en ese contenedor). La contraseña se hashea con Argon2id. El *target* `migrator` del Dockerfile incluye `argon2-cffi`, una dependencia ya aprobada. Si la contraseña está vacía, la semilla falla con un mensaje claro.
- **Contraseña del rol:** `make db-secrets` genera `secrets/fleet_api_password`.

### 5. Dashboard
- **Herramientas:** Vite, React 19 y TypeScript `strict` (ver las versiones en `proposal.md`).
- **Estructura** según `apps/dashboard/CLAUDE.md`: `api/`, `realtime/`, `features/{auth,map,alerts}` y `store/`.
- **Mapa:** MapLibre con teselas raster de OpenStreetMap y atribución (ADR-009). Los vehículos son una capa GeoJSON coloreada por `status`, no elementos del DOM.
- **Tiempo real:** `realtime/useFleetStream` usa `EventSource('/v1/stream', { withCredentials: true })` y expone el estado de la conexión. Los reductores puros del *store* aplican `snapshot`, `vehicles.updated` y `alert.created`, y deduplican las alertas por `id`.
- **REST:** TanStack Query para `/v1/auth/me`. El estado en vivo va al *store*, no a Query.
- **Desviación de `apps/dashboard/CLAUDE.md`, aprobable con esta propuesta:**
  - **Sin OpenAPI generado:** los tipos de `api/` se escriben a mano. La superficie es de 2 endpoints y 3 eventos SSE, y generarlos exigiría una dependencia más (`openapi-typescript`) y exponer `/openapi.json`. Una prueba de contrato del backend fija la forma de `VehicleView` y `AlertView`.
  - **Sin Prettier:** formato con la configuración de ESLint.

### 6. nginx y Compose
- **Imagen del dashboard:** `apps/dashboard/Dockerfile` con dos etapas: compila con `node` (imagen fijada) y `pnpm`, y sirve con `nginx:1.27-alpine` como usuario no root (uid 101), en el puerto 8080, con `tmpfs` para los directorios temporales y la configuración propia.
- **Proxy y cabeceras:** `/v1/` va a `fleet-api:8000` con `proxy_buffering off` para el SSE. nginx añade las cabeceras `nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `X-Frame-Options: DENY` y `Permissions-Policy`. No usa `no-referrer` porque la política de teselas de OpenStreetMap bloquea los navegadores que no envían `Referer` (403 visto en la verificación manual); así a terceros solo llega el origen, nunca la ruta. Las respuestas de la API mantienen `no-referrer`.
- **Compose:** `fleet-api` está en la red `backend` (base de datos y Kafka) y en `edge` (para nginx), sin publicar puertos. Recibe la clave **privada** de sesiones, su contraseña de rol y `ALLOWED_ORIGIN`. `dashboard` publica `127.0.0.1:8080`.

## Risks / Trade-offs

- **[Riesgo] Si `fleet-api` se reinicia, el consumidor efímero pierde los cambios intermedios.** → Mitigación: el cliente reconecta y recibe un `snapshot` nuevo de la base de datos.
- **[Compromiso] Los límites de login viven en memoria, por instancia.** → Aceptado (`SECURITY.md` §5).
- **[Riesgo] Las teselas de OSM requieren internet y tienen una política de uso.** → Aceptable para la demo local (ADR-009).
- **[Compromiso] Tipos del dashboard escritos a mano.** → La prueba de contrato del backend evita que se desvíen en lo esencial.

## Migration Plan

- **Despliegue:** la migración `0005` es aditiva. Se completa `SEED_OPERATOR_PASSWORD` en `.env` y se ejecuta `make up`.
- **Reversión:** `alembic downgrade 0004`.
