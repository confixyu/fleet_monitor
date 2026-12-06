# Modelo de datos

> Esquemas de PostgreSQL (TimescaleDB + PostGIS) y tópicos de Kafka. Justificación en [ADR-004](../02-adr/ADR-004-persistencia-timescaledb-postgis.md) y [ADR-003](../02-adr/ADR-003-bus-de-eventos-kafka.md).
> Las migraciones reales viven en `infra/db/migrations/` y deben coincidir con este documento.

## 1. Esquemas y propiedad

| Esquema | Contenido | Escribe | Lee |
|---|---|---|---|
| `telemetry` | Histórico de puntos (hypertable) y agregados | `processor_rw` | `fleet_api`, `verify_ro` |
| `fleet` | Vehículos, dispositivos, zonas, estado actual, detenciones, alertas, outbox | `processor_rw` | `fleet_api`, `verify_ro` |
| `auth` | Operadores | migraciones / semillas | `fleet_api` |
| `agent` | Checkpoints y conversaciones de LangGraph | `agent_rw` | `agent_rw` |

`ingestion` **no tiene rol de base de datos**: solo publica en Kafka.

## 2. Tablas

### 2.1 `telemetry.telemetry_points`: hypertable (cumple los 5 criterios del ADR-004)

```sql
CREATE TABLE telemetry.telemetry_points (
  vehicle_id   UUID        NOT NULL,
  recorded_at  TIMESTAMPTZ NOT NULL,   -- hora del evento (dispositivo)
  received_at  TIMESTAMPTZ NOT NULL,   -- hora de recepción (servidor)
  event_id     UUID        NOT NULL,   -- UUIDv7 generado en el dispositivo
  device_id    UUID        NOT NULL,   -- del token: trazabilidad y no repudio
  location     GEOGRAPHY(POINT, 4326) NOT NULL,
  accuracy_m   REAL,
  speed_kmh    REAL,
  heading_deg  REAL,
  battery_pct  SMALLINT,
  PRIMARY KEY (vehicle_id, recorded_at)  -- idempotencia: un vehículo no está en dos sitios a la vez
);

-- Chunk de 6 h: chunk activo + índices ≈ 25 % de 16 GB de RAM (cálculo en ADR-004)
SELECT create_hypertable('telemetry.telemetry_points', by_range('recorded_at', INTERVAL '6 hours'));

ALTER TABLE telemetry.telemetry_points SET (
  timescaledb.compress,
  timescaledb.compress_segmentby = 'vehicle_id',
  timescaledb.compress_orderby   = 'recorded_at DESC'
);
-- 7 días > ventana offline de 24 h: los datos tardíos caen en chunks sin comprimir
SELECT add_compression_policy('telemetry.telemetry_points', INTERVAL '7 days');
SELECT add_retention_policy('telemetry.telemetry_points', INTERVAL '90 days');
```

- La clave primaria `(vehicle_id, recorded_at)` sirve a la vez para la **deduplicación** (`ON CONFLICT DO NOTHING`) y para la consulta de recorrido por vehículo y rango de tiempo.
- Consecuencia aceptada: dos lecturas distintas del mismo vehículo con el mismo instante exacto (resolución de microsegundos) se consideran la misma.

### 2.2 `telemetry.vehicle_stats_5m`: agregado continuo (evolución, no implementado)

Diseño previsto para estadísticas de 1 año sin recorrer el histórico crudo; ninguna migración lo crea todavía.

```sql
CREATE MATERIALIZED VIEW telemetry.vehicle_stats_5m WITH (timescaledb.continuous) AS
SELECT vehicle_id,
       time_bucket('5 minutes', recorded_at) AS bucket,
       avg(speed_kmh) AS avg_speed_kmh,
       max(speed_kmh) AS max_speed_kmh,
       count(*)       AS points
FROM telemetry.telemetry_points
GROUP BY vehicle_id, bucket;

SELECT add_continuous_aggregate_policy('telemetry.vehicle_stats_5m',
  start_offset => INTERVAL '2 days', end_offset => INTERVAL '5 minutes', schedule_interval => INTERVAL '5 minutes');
SELECT add_retention_policy('telemetry.vehicle_stats_5m', INTERVAL '1 year');
```

`start_offset` de 2 días: los datos tardíos (hasta 24 h) se reflejan en el agregado.

### 2.3 Tablas normales del esquema `fleet` (no cumplen los criterios de hypertable)

```sql
CREATE TABLE fleet.vehicles (
  id         UUID PRIMARY KEY,
  plate      TEXT NOT NULL UNIQUE,
  alias      TEXT,                      -- dato no confiable si llega al LLM (SECURITY.md, A2)
  active     BOOLEAN NOT NULL DEFAULT true,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE fleet.devices (
  id         UUID PRIMARY KEY,
  vehicle_id UUID NOT NULL REFERENCES fleet.vehicles(id),
  label      TEXT,
  revoked_at TIMESTAMPTZ,               -- revocación de tokens (Should)
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE fleet.zones (
  id        UUID PRIMARY KEY,
  name      TEXT NOT NULL,
  zone_type TEXT NOT NULL CHECK (zone_type IN ('critical', 'restricted', 'depot')),
  area      GEOGRAPHY(POLYGON, 4326) NOT NULL
);
CREATE INDEX zones_area_gix ON fleet.zones USING GIST (area);

-- Modelo de lectura: una fila por vehículo, upsert constante
CREATE TABLE fleet.vehicle_state (
  vehicle_id           UUID PRIMARY KEY REFERENCES fleet.vehicles(id),
  last_location        GEOGRAPHY(POINT, 4326) NOT NULL,
  last_seen_at         TIMESTAMPTZ NOT NULL,   -- hora del evento del punto más reciente
  last_received_at     TIMESTAMPTZ NOT NULL,
  speed_kmh            REAL,
  status               TEXT NOT NULL CHECK (status IN ('moving', 'stopped', 'offline')),
  stopped_since        TIMESTAMPTZ,
  stop_anchor          GEOGRAPHY(POINT, 4326), -- punto de referencia de la detención en curso
  stop_candidate_since TIMESTAMPTZ,            -- inicio de una detención aún no confirmada (< STOP_MIN_SECONDS)
  current_zone_id      UUID REFERENCES fleet.zones(id),
  updated_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX vehicle_state_status_idx ON fleet.vehicle_state (status, current_zone_id);

CREATE TABLE fleet.stops (
  id         UUID PRIMARY KEY,
  vehicle_id UUID NOT NULL REFERENCES fleet.vehicles(id),
  zone_id    UUID REFERENCES fleet.zones(id),
  location   GEOGRAPHY(POINT, 4326) NOT NULL,
  started_at TIMESTAMPTZ NOT NULL,
  ended_at   TIMESTAMPTZ
);
-- Como máximo una detención abierta por vehículo
CREATE UNIQUE INDEX stops_one_open_per_vehicle ON fleet.stops (vehicle_id) WHERE ended_at IS NULL;

CREATE TABLE fleet.alerts (
  id           UUID PRIMARY KEY,
  alert_type   TEXT NOT NULL CHECK (alert_type IN ('PROLONGED_STOP_IN_CRITICAL_ZONE')),
  severity     TEXT NOT NULL CHECK (severity IN ('critical', 'warning', 'info')),
  vehicle_id   UUID NOT NULL REFERENCES fleet.vehicles(id),
  stop_id      UUID NOT NULL REFERENCES fleet.stops(id),
  zone_id      UUID REFERENCES fleet.zones(id),
  triggered_at TIMESTAMPTZ NOT NULL,
  status       TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'acknowledged', 'resolved')),
  UNIQUE (alert_type, stop_id)             -- una sola alerta por detención (RF-08)
);
CREATE INDEX alerts_open_idx ON fleet.alerts (status, triggered_at DESC);

-- Outbox transaccional: los eventos se escriben en la misma transacción que el estado y el
-- *relay* del procesador los publica después en Kafka, al menos una vez.
-- `event_id` es determinista: reprocesar un lote choca con la clave única y no duplica.
CREATE TABLE fleet.outbox (
  seq           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,  -- orden de publicación
  event_id      UUID NOT NULL UNIQUE,
  topic         TEXT NOT NULL,
  partition_key UUID NOT NULL,                                    -- vehicle_id
  payload       JSONB NOT NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  published_at  TIMESTAMPTZ                                       -- nulo mientras está pendiente
);
CREATE INDEX outbox_pending_idx ON fleet.outbox (seq) WHERE published_at IS NULL;
```

### 2.4 `auth.operators`

```sql
CREATE TABLE auth.operators (
  id            UUID PRIMARY KEY,
  email         TEXT NOT NULL UNIQUE,     -- guardado en minúsculas
  password_hash TEXT NOT NULL,            -- Argon2id (ADR-017)
  role          TEXT NOT NULL DEFAULT 'operator' CHECK (role IN ('operator')),
  disabled_at   TIMESTAMPTZ,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

### 2.5 Esquema `agent`

Las tablas las crea el checkpointer de LangGraph para PostgreSQL al iniciar (`setup()`), con el rol `agent_rw`, que solo tiene permisos sobre este esquema.

## 3. Roles y permisos

| Rol | Permisos | `statement_timeout` |
|---|---|---|
| `migrator` | Dueño de los esquemas; solo lo usa `db-migrate` | — |
| `processor_rw` | `INSERT` en `telemetry_points`; `SELECT, INSERT, UPDATE` en `vehicle_state`, `stops`, `alerts`; `SELECT, INSERT, UPDATE, DELETE` en `outbox`; `SELECT` en `vehicles`, `devices`, `zones` | 30 s |
| `fleet_api` | `SELECT` en `telemetry.*` y `fleet.*`; `SELECT` en `auth.operators` | 5 s |
| `agent_rw` | Todo sobre el esquema `agent`; nada más | 5 s |
| `verify_ro` | `SELECT` en `telemetry` y `fleet` (incluye `zones`, `vehicle_state`, `stops`, `alerts` y `outbox`) | 60 s |

Ningún servicio usa el superusuario. Se verifica con una prueba de integración: con `agent_rw`, leer `fleet.vehicle_state` debe fallar (SECURITY.md, D2).

## 4. Tópicos de Kafka

| Tópico | Clave | Particiones | Retención | Productor | Consumidor (grupo) | Esquema |
|---|---|---|---|---|---|---|
| `telemetry.raw.v1` | `vehicle_id` | 12 | 7 días | `ingestion` | `processor` (`processor`, `earliest`) | [telemetry-point.v1](../../contracts/telemetry-point.v1.schema.json) |
| `telemetry.raw.dlq.v1` | `vehicle_id` | 3 | 14 días | `processor` | Revisión manual | Bytes originales + headers de error |
| `vehicle.state-changed.v1` | `vehicle_id` | 12 | 3 días | `processor` | `fleet-api` (un grupo por instancia, `latest`) | [vehicle-state-changed.v1](../../contracts/vehicle-state-changed.v1.schema.json) |
| `alerts.v1` | `vehicle_id` | 6 | 30 días | `processor` | `fleet-api` (un grupo por instancia, `latest`) | [alert.v1](../../contracts/alert.v1.schema.json) |

- Creación explícita en `kafka-init` (`auto.create.topics.enable=false`).
- Replicación 1 en local (un broker); en la nube RF=2 en dev y 3 en prod (Terraform).
- Catálogo formal: [`contracts/asyncapi.yaml`](../../contracts/asyncapi.yaml).

## 5. Consultas clave

**Pregunta principal del operador** (herramienta `find_stopped_vehicles`, endpoint `GET /v1/vehicles/stopped`):

```sql
SELECT v.plate, v.alias, s.vehicle_id, z.name AS zone_name, z.zone_type,
       s.stopped_since, now() - s.stopped_since AS stopped_for,
       ST_Y(s.last_location::geometry) AS lat, ST_X(s.last_location::geometry) AS lon
FROM fleet.vehicle_state s
JOIN fleet.vehicles v ON v.id = s.vehicle_id
JOIN fleet.zones   z ON z.id = s.current_zone_id
WHERE s.status = 'stopped'
  AND z.zone_type = $1
  AND s.stopped_since <= now() - make_interval(mins => $2)
ORDER BY s.stopped_since;
```

Lee el **modelo de lectura** (`vehicle_state`, como mucho 5.000 filas), nunca la hypertable.

**Recorrido de un vehículo** (`GET /v1/vehicles/{id}/track`, evolución): rango acotado (máximo 24 h por consulta) sobre la hypertable, usando la clave primaria y la exclusión de *chunks*.

## 6. Semillas

- Zonas en Bogotá (al menos 3 críticas, 1 restringida y 1 depósito).
- Vehículos y dispositivos para los usuarios virtuales de k6 y para el móvil.
- Un operador (`SEED_OPERATOR_EMAIL` / `SEED_OPERATOR_PASSWORD` desde `.env`).
- **Escenario de demo:** vehículos "detenidos hace 25 minutos" en zonas críticas, para responder la pregunta principal sin esperar 20 minutos.
