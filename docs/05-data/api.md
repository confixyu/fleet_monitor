# API REST y SSE

> Contrato HTTP de los servicios. Los cuerpos de telemetría están definidos formalmente en [`contracts/`](../../contracts/README.md). FastAPI genera el OpenAPI de cada servicio en `/openapi.json` (solo en `dev`); los tipos del dashboard se generan desde ahí.

## 1. Convenciones

| Aspecto | Regla |
|---|---|
| Versionado | Prefijo `/v1` |
| Formato | JSON UTF-8; fechas ISO 8601 en UTC (`2026-12-05T15:04:05.123Z`) |
| Identificadores | UUID (UUIDv7 para `event_id`) |
| Errores | `application/problem+json` (RFC 9457): `type`, `title`, `status`, `detail`, `request_id`. **Nunca** trazas internas |
| Correlación | Cabecera `X-Request-ID` (se genera si no llega); `traceparent` se propaga |
| Caché | `Cache-Control: no-store` en respuestas con datos de la flota |
| Autenticación | Dispositivo: `Authorization: Bearer <JWT>`. Operador: cookie `session` (o `Bearer` en la llamada `agent → fleet-api`) |

## 2. `ingestion` (puerto 8001)

### `POST /v1/telemetry/batches`
- **Auth:** JWT de dispositivo (`aud=fleet-ingestion`).
- **Cabeceras:** `Content-Type: application/json`, `Content-Encoding: gzip` (opcional), `Idempotency-Key: <batch_id>`.
- **Cuerpo:** [`telemetry-batch.v1`](../../contracts/telemetry-batch.v1.schema.json), máximo 500 puntos y 1 MB (también tras descomprimir). **Sin `vehicle_id`.**

| Respuesta | Cuándo |
|---|---|
| `202` | Al menos un punto aceptado y publicado. Cuerpo: `{"batch_id", "accepted": [event_id], "rejected": [{"event_id", "reason"}]}` |
| `400` | JSON ilegible o gzip inválido |
| `401` | Token ausente, inválido, vencido, con otro `aud` o de un dispositivo revocado |
| `413` | Cuerpo > 1 MB (antes o después de descomprimir) |
| `415` | `Content-Type` o `Content-Encoding` no soportados |
| `422` | No cumple el contrato (estructura, más de 500 puntos, campos extra) o **todos** los puntos rechazados |
| `429` | Límite de tasa del dispositivo; incluye `Retry-After` |
| `503` | Kafka no disponible; incluye `Retry-After` |

Motivos de rechazo por punto (`reason`): `out_of_range`, `future_timestamp`, `too_old` (fuera de la ventana offline), `invalid_format`.

### `GET /health`
`200 {"status": "ok"}`. Sin autenticación, sin datos internos.

## 3. `fleet-api` (vía nginx en `:8080`)

### Autenticación

| Método y ruta | Descripción | Respuestas |
|---|---|---|
| `POST /v1/auth/login` | `{"email", "password"}`. Verifica `Origin`. Límite por IP | `204` + `Set-Cookie: session=…; HttpOnly; Secure; SameSite=Strict; Path=/; Max-Age=28800` · `401` (mensaje genérico, sin revelar si el email existe) · `429` |
| `POST /v1/auth/logout` | Borra la cookie | `204` |
| `GET /v1/auth/me` | Operador actual | `200 {"id", "email", "role"}` · `401` |

### Consultas (requieren sesión de operador)

| Método y ruta | Parámetros | Respuesta `200` |
|---|---|---|
| `GET /v1/vehicles` | `plate` (opcional, búsqueda exacta, `^[A-Z0-9-]{3,10}$`) | `[VehicleView]` |
| `GET /v1/vehicles/stopped` | `min_minutes` (1–1440, obligatorio), `zone_type` (`critical`/`restricted`/`depot`, opcional) | `[StoppedVehicleView]` |
| `GET /v1/alerts` | `limit` (1–200, por defecto 100), `severity` (`critical`/`warning`/`info`, opcional) | `[AlertView]`, solo alertas abiertas |

- `VehicleView`: `vehicle_id`, `plate`, `status`, `lat`, `lon`, `speed_kmh`, `last_seen_at`, `stopped_since`, `zone` (`{id, name, zone_type}` o `null`).
- `StoppedVehicleView`: `vehicle_id`, `plate`, `stopped_since`, `stopped_for_minutes`, `zone`.
- `AlertView`: `id`, `alert_type`, `severity`, `vehicle_id`, `plate`, `zone`, `triggered_at`, `message`.

**Evolución (no implementado en el MVP):** `GET /v1/vehicles/{vehicle_id}`, `GET /v1/vehicles/{vehicle_id}/track` (recorrido, máximo 24 h por consulta), `GET /v1/zones` (polígonos en GeoJSON) y `GET /v1/fleet/summary` (conteo por estado).

Los parámetros se validan con tipos y rangos: un valor fuera de rango responde `422`, nunca llega a la consulta SQL.

### `GET /v1/stream` (SSE)

- **Auth:** cookie de sesión. Sin cookie → `401`.
- **Cabeceras de respuesta:** `Content-Type: text/event-stream`, `Cache-Control: no-store`, `X-Accel-Buffering: no`.

| Evento | Cuándo | `data` |
|---|---|---|
| `snapshot` | Al conectar o reconectar | `{"vehicles": [VehicleView], "open_alerts": [AlertView]}` |
| `vehicles.updated` | Como máximo una vez por segundo | `{"vehicles": [VehicleView]}`, solo los que cambiaron |
| `alert.created` | Inmediato; con `id:` para `Last-Event-ID` | `AlertView` |
| `heartbeat` | Cada 15 s | `{"ts"}` |

### `GET /health`
Igual que en `ingestion`.

## 4. `agent` (vía nginx en `:8080`)

### `POST /v1/chat`

- **Auth:** cookie de sesión; verifica `Origin`. Límite de 10 preguntas por minuto por operador.
- **Cuerpo:** `{"message": string (1–1000 caracteres), "conversation_id": uuid (opcional)}`.
- **Respuesta:** `200 text/event-stream`:

| Evento | `data` |
|---|---|
| `conversation` | `{"conversation_id"}` (primer evento) |
| `tool_call` | `{"name", "args"}` |
| `tool_result` | `{"name", "ok": bool}` (sin los datos completos) |
| `token` | `{"text"}` |
| `done` | `{"usage": {"input_tokens", "output_tokens"}}` |
| `error` | `{"code": "assistant_unavailable" \| "data_unavailable" \| "limit_exceeded", "message"}` |

| Errores HTTP | Cuándo |
|---|---|
| `401` | Sin sesión |
| `403` | `Origin` no permitido |
| `422` | Mensaje vacío o demasiado largo |
| `429` | Límite de preguntas por minuto |

### `GET /health`
Igual que en los demás.

## 5. Cabeceras de seguridad (nginx, para el dashboard y la API)

`Content-Security-Policy` (por defecto `'self'`; teselas del mapa permitidas explícitamente), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY` (además de `frame-ancestors 'none'`), `Permissions-Policy: geolocation=()`. En la nube se agrega `Strict-Transport-Security`.
