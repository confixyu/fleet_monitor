# Proposal

## Why

Hoy el procesador solo guarda el histórico de puntos: el sistema no sabe si un vehículo se mueve, está detenido o perdió la señal, ni detecta riesgos. Este change construye el **core** del producto, el contexto Fleet Tracking: el agregado `VehicleTracking` con sus invariantes, la detección de detenciones y zonas, la alerta de detención prolongada en zona crítica y la publicación fiable de esos hechos. Sobre esto se construyen el mapa en vivo (change 3) y el agente (change 4).

Es el change 2 del orden de entrega (`docs/01-problem/requirements.md` §6). Implementa:
- **Requisitos:** RF-05 a RF-11.
- **Controles de seguridad:** D5 (logs del dominio) y D2 (permisos nuevos del rol `processor_rw`).
- **Decisiones que aplica:** ADR-003, ADR-004 y ADR-012, y el diseño de `docs/03-architecture/domain-design.md` y `docs/05-data/stream-processing.md`.

## What Changes

- **Agregado `VehicleTracking`** (dominio puro) con `apply(point, zones, config, policies)` y `sweep(now, config, policies)` (barrido: sin señal y alertas de vehículos que dejan de enviar). Protege las invariantes I1 a I6:
  - el estado nunca retrocede;
  - como máximo una detención abierta;
  - una sola alerta por detención;
  - solo los puntos en vivo generan alertas;
  - la detención exige histéresis;
  - la hora del evento y la de recepción son tipos distintos.
- **Estado actual por vehículo** (`moving`, `stopped`, `offline`), monótono por hora del evento. Los datos tardíos se guardan en el histórico sin alterar el estado; los nuevos pero diferidos sí actualizan el estado, sin alertas en vivo (RF-05, RF-09).
- **Detección de detenciones** con histéresis (< 3 km/h y < 30 m durante > 60 s; salida con ≥ 5 km/h o > 50 m). Se apoya en `StopDetectionRules` y en el historial de detenciones (`fleet.stops`) (RF-07).
- **Detección de zonas** por lote con PostGIS. Si un punto cae en varias zonas, prevalece la más severa. Incluye semillas de zonas en Bogotá: 3 críticas, 1 restringida y 1 depósito (RF-06).
- **Alerta `PROLONGED_STOP_IN_CRITICAL_ZONE`**, una sola por detención, cuando la detención supera `STOP_ALERT_MINUTES` (20; 2 en modo demo). La decide `AlertPolicy` (RF-08).
- **Sweeper cada 30 s**, con exclusión mutua por *advisory lock*. Marca `offline` a los vehículos sin datos durante más de `OFFLINE_AFTER_MINUTES` (5), según la hora de recepción, y evalúa las detenciones prolongadas de vehículos que dejaron de enviar (RF-10).
- **Eventos con outbox transaccional:**
  - `vehicle.state-changed.v1` y `alerts.v1` se escriben en `fleet.outbox` en la misma transacción que el estado.
  - Un *relay* los publica en Kafka con clave `vehicle_id`.
  - Entrega **al menos una vez**: los consumidores deduplican por `event_id` / `alert_id`.
- **DLQ (RF-11):** un mensaje que no cumple `telemetry-point.v1` va a `telemetry.raw.dlq.v1` con el motivo en las cabeceras y **ya no pausa la partición**. **BREAKING** respecto al comportamiento de `walking-skeleton`: el requisito "Mensaje que no cumple el contrato" cambia.
- **Simulador:** una parte de los vehículos se detiene dentro de zonas críticas, para ejercitar detenciones y alertas en local.
- **Deuda de `walking-skeleton` resuelta aquí:** N4. Si una partición se revoca entre el `getmany` y el `seek`, `_rewind` ya no hace fallar el proceso.

**Fuera de alcance:**
- Consumo de los eventos y SSE en el dashboard (change 3).
- API REST (change 3).
- Herramientas del agente y escenario semilla "vehículos detenidos hace 25 min" para las evals (change 4).
- Reprocesar la DLQ (se revisa a mano).
- Alertas distintas de `PROLONGED_STOP_IN_CRITICAL_ZONE`.
- Editor de geocercas (Won't).

**Riesgos y casos borde:**
- **Datos:**
  - Puntos fuera de orden dentro de un lote: se ordenan por `recorded_at` por vehículo.
  - Dato tardío durante una detención abierta.
  - Ruido de GPS: un punto con `accuracy_m > 100` no mueve el ancla.
  - Zonas solapadas.
  - Reloj del teléfono desfasado: "sin señal" usa la hora de recepción (AUD-007).
- **Concurrencia:** el consumidor y el sweeper actualizan el mismo `vehicle_state`. Se resuelve con bloqueo de fila por vehículo en la transacción.
- **Resiliencia:**
  - Caída entre el guardado y la publicación: el outbox la cubre.
  - Eventos duplicados en Kafka: aceptados, porque la entrega es al menos una vez.
  - La DLQ no disponible no debe bloquear ni perder: el mensaje no se confirma hasta que la DLQ confirma.
- **Seguridad:** los logs del dominio no registran coordenadas (D5). El mensaje de la alerta se genera en el servidor a partir de datos estructurados, nunca con texto del dispositivo.

**Revisores:** `architecture-guardian` (siempre; es el core del DDD), `streaming-resilience-reviewer` (Kafka, outbox, DLQ, sweeper y migración) y `security-reviewer` (permisos de rol nuevos y logs).

**Dependencias nuevas:** ninguna. La geometría la resuelve PostGIS. No se usan librerías geométricas en Python.

## Capabilities

### New Capabilities

- `vehicle-tracking`: estado actual de cada vehículo, detección de detenciones con histéresis, zona actual, tratamiento de datos tardíos y diferidos, y paso a `offline` por el sweeper.
- `fleet-alerts`: generación de la alerta de detención prolongada en zona crítica, una sola por detención y solo con datos en vivo.
- `fleet-events`: publicación fiable (outbox, entrega al menos una vez) de los cambios de estado y las alertas en el bus, según los contratos `vehicle-state-changed.v1` y `alert.v1`.

### Modified Capabilities

- `telemetry-history`: un mensaje que no cumple el contrato va a la DLQ en lugar de pausar la partición. Este delta depende de que `walking-skeleton` se archive antes, porque es el change que crea esta capacidad.
- `fleet-simulation`: el simulador incluye vehículos que se detienen dentro de zonas críticas.

## Impact

- **Código del procesador:**
  - `processor/domain`: agregado, `StopDetectionRules`, `AlertPolicy`, eventos de dominio y value objects nuevos.
  - `processor/application`: `ProcessTelemetryBatch` ampliado, caso de uso `SweepVehicleStates` y puertos `VehicleTrackingRepository`, `ZoneLocator`, `DomainEventOutbox` y `Clock`.
  - `processor/infrastructure`: repositorio por agregado, localizador PostGIS, outbox y *relay*, *mappers* a los contratos y productor de DLQ.
  - `processor/interfaces`: consumidor con DLQ y sweeper.
- **Base de datos:** migración nueva `0002` con:
  - `fleet.zones`, `fleet.vehicle_state`, `fleet.stops`, `fleet.alerts` y `fleet.outbox`;
  - los índices de `data-model.md`;
  - los permisos nuevos de `processor_rw`.

  También se añaden semillas de zonas. La migración `0001` no se modifica.
- **Kafka:** se crean los tópicos `vehicle.state-changed.v1` (12 particiones), `alerts.v1` (6) y `telemetry.raw.dlq.v1` (3) en `kafka-init`.
- **Herramientas y documentación:**
  - `tools/load/fleet.js`: vehículos que se detienen.
  - `docs/05-data/data-model.md`: `fleet.outbox` y permisos.
  - `docs/03-architecture/flows.md`: F2 y F3 con el outbox.
- **Contratos:** se usan `vehicle-state-changed.v1` y `alert.v1` sin cambios.
