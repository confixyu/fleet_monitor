# Proposal

## Why

Hoy no existe ningún flujo ejecutable: el backend es un esqueleto de paquetes vacío y no hay entorno local. Este change construye el primer corte de punta a punta, `dispositivo → ingestion → Kafka → processor → hypertable`, ya autenticado, limitado e idempotente. Así se validan temprano las decisiones de mayor riesgo (Kafka con commit tras persistir, hypertable dimensionada, JWT por dispositivo) y los changes siguientes tienen una base real sobre la que crecer.

Es el change 1 del orden de entrega (`docs/01-problem/requirements.md` §6). Implementa RF-01, RF-02, RF-03, RF-04 y RF-52, y RNF-03, RNF-07, RNF-09 y RNF-11. Aplica los ADR-002, 003, 004, 011, 012, 015, 016, 017 y 018.

## What Changes

- **Entorno local con un comando (`make up`):** Docker Compose con Kafka (KRaft), TimescaleDB + PostGIS, creación explícita de tópicos, migración inicial y semillas. Imágenes con versión fijada, usuarios no root, secretos por contenedor y puertos solo en `127.0.0.1` (RF-52, RNF-11).
- **Migración inicial (Alembic con SQL explícito):**
  - Esquemas `telemetry` y `fleet`.
  - Hypertable `telemetry.telemetry_points` con *chunks* de 6 h y políticas de compresión (7 días) y retención (90 días) (RNF-07).
  - Tablas `fleet.vehicles` y `fleet.devices`.
  - Roles `migrator`, `processor_rw` y `verify_ro`, con mínimo privilegio y `statement_timeout`.
- **Aprovisionamiento de dispositivos:** un script fuera del paquete `fleet` emite el JWT EdDSA de cada dispositivo semilla. Implementa `make device-token` y genera los tokens del simulador. La clave privada solo existe en ese script (ADR-017).
- **`ingestion`:** `POST /v1/telemetry/batches` y `GET /health`.
  - Verifica el JWT del dispositivo y toma el `vehicle_id` y el `device_id` del token, nunca del cuerpo.
  - Aplica límites de 1 MB (también tras descomprimir gzip) y 500 puntos.
  - Valida estrictamente contra `telemetry-batch.v1` y acepta parcialmente por `event_id`.
  - Publica en `telemetry.raw.v1` con clave `vehicle_id` y `acks=all`. Responde `202`, `401`, `413`, `415`, `422` o `503`, con errores genéricos y cabeceras de seguridad (RF-01, RF-02, RF-03).
- **`processor` (solo persistencia):** consume `telemetry.raw.v1` por lotes, inserta en la hypertable con `ON CONFLICT DO NOTHING` y confirma offsets **solo después de persistir**. Expone `/health` (RF-04).
- **Simulador k6 básico:** cientos de vehículos semilla envían lotes con su token. Tiene un umbral de p95 < 300 ms (RNF-03) y una verificación SQL de que los puntos llegaron sin duplicados.
- **Workflow `backend-ci`:** ruff, mypy, import-linter, pytest y `make spec-check` en cada push que toque el backend o los contratos (RNF-09).

**Fuera de alcance** (llega en changes posteriores):
- Estado del vehículo, zonas, detenciones, alertas, datos tardíos, DLQ y *sweeper* (change 2).
- Login de operador, SSE, dashboard y mapa (change 3).
- Agente (change 4).
- k6 con duplicados y errores, `verify-load` y caos (change 5).
- Móvil (changes 6 y 7).
- Límites de tasa por dispositivo (B9, Should) y revocación de dispositivos (B10, Should).

**Riesgos y casos borde:**
- **Datos:**
  - Un lote reenviado tras un timeout duplica mensajes en Kafka; la clave primaria `(vehicle_id, recorded_at)` lo neutraliza.
  - Dos lecturas en el mismo instante exacto se consideran la misma (consecuencia aceptada en `data-model.md`).
- **Resiliencia:**
  - Si la base de datos cae, el procesador no debe confirmar offsets.
  - Si Kafka cae, la ingesta responde `503` y el cliente reintenta.
  - Sin DLQ en este change, un mensaje que no cumple el contrato detiene el consumo sin confirmar, en lugar de perderse. Es improbable, porque solo `ingestion` publica y valida.
- **Seguridad:**
  - Suplantación de vehículo.
  - Tokens con `alg=none`, vencidos, con otro `aud` o firmados con otra clave.
  - Bombas gzip.
  - Fugas de trazas en errores.
  - Coordenadas en los logs.
- **Operación:** la RAM disponible para Docker (8 GB) debe alcanzar para Kafka y TimescaleDB juntos.

**Revisores:** `architecture-guardian` (siempre), `streaming-resilience-reviewer` (ingestion, processor, migraciones, Compose, k6) y `security-reviewer` (interfaz HTTP, Docker, Compose, secretos).

**Dependencias nuevas:** ninguna de Python; se usan las ya aprobadas en `pyproject.toml`. Se añaden imágenes de contenedor con versión fijada, que hay que confirmar al implementar: `apache/kafka`, `timescale/timescaledb-ha` (pg17), `python:3.13-slim` y `grafana/k6`.

## Capabilities

### New Capabilities

- `telemetry-ingestion`: recepción autenticada de lotes de telemetría de dispositivos. Cubre validación, límites, aceptación parcial y publicación en el bus de eventos.
- `telemetry-history`: persistencia idempotente del histórico de puntos, con commit tras persistir, retención y compresión por política.
- `device-provisioning`: emisión de credenciales (JWT EdDSA) por dispositivo, con la clave privada aislada del resto del sistema.
- `local-environment`: el sistema completo se levanta con un comando, con salud por servicio, mínimo privilegio en base de datos, secretos por contenedor y puertos cerrados.
- `fleet-simulation`: simulación de flota con k6 que envía telemetría como lo haría el móvil y verifica latencia y llegada de los datos.
- `ci-quality-gates`: verificaciones automáticas del backend y de las specs en la integración continua.

### Modified Capabilities

(ninguna: aún no hay specs)

## Impact

- **Código nuevo:**
  - `services/backend/src/fleet/ingestion/` y `services/backend/src/fleet/processor/`, en sus 4 capas y su `bootstrap.py`.
  - `services/backend/src/fleet/shared/`: config, logging, reloj y verificación de JWT.
  - `services/backend/scripts/` (aprovisionamiento) y `services/backend/Dockerfile`.
- **Infraestructura:** `infra/docker-compose.yml`, `infra/db/` (Alembic, migración inicial y semillas) y la creación de tópicos.
- **Herramientas:** `tools/load/` (k6), `.github/workflows/backend-ci.yml`, `Makefile` (`up`, `device-token`, `load`) y `.env.example` (variables nuevas, sin valores reales).
- **Contratos:** se usan `telemetry-batch.v1` y `telemetry-point.v1` sin cambios.
- **Sin efecto sobre:** dashboard, móvil y Terraform.
