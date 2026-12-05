# Tasks

> Rutas de backend relativas a `services/backend/`. Cada tarea empieza por su prueba, que **se ve fallar** antes de implementar (AUD-011), y cambia menos de 300 líneas. Los *fakes* van en `tests/fakes/`. Toda modificación del bucle del consumidor lleva una prueba de rebalanceo (AUD-012).

## 1. Dominio del core (`processor/domain`)

- [x] 1.1 Value objects y clasificación en `src/fleet/processor/domain/`:
  - `VehicleStatus`, `ZoneType` (con severidad), `ZoneRef`, `StopId`, `AlertId` y `Plate`.
  - `StopDetectionRules`, con los 5 umbrales validados.
  - `classify(point, last_seen_at, live_threshold)` → `LATE`, `DEFERRED` o `LIVE`.

  Pruebas en `tests/unit/processor/domain/test_values.py` y `test_classify.py`: límites de 120 s y punto igual a `last_seen_at` → `LATE`. Verificar con `make test`.
- [x] 1.2 Agregado `VehicleTracking.apply` (`domain/tracking.py`): estado monótono (I1), candidata y detención con histéresis (I5), ancla que ignora `accuracy_m > 100`, una detención abierta (I2), zona actual con severidad y eventos `VehicleStateChanged`, `StopStarted` y `StopEnded`. Pruebas en `tests/unit/processor/domain/test_vehicle_tracking.py`, que cubren cada escenario de la spec `vehicle-tracking`:
  - dato tardío;
  - puntos desordenados;
  - repetido;
  - detención confirmada;
  - parada breve;
  - ruido sin salida;
  - salida de la detención;
  - precisión mala;
  - zonas solapadas;
  - fuera de zona.

  Verificar con `make test`.
- [x] 1.3 `AlertPolicy` (`Protocol`) y `ProlongedStopInCriticalZone`; `sweep` (por hora de recepción) y `evaluate_alerts` (privado) e identificadores `uuid5` deterministas (`StopId`, `AlertId`, `event_id`). Pruebas en `tests/unit/processor/domain/test_alert_policy.py` y `test_offline.py`:
  - alerta en el minuto exacto;
  - una sola alerta (I3);
  - punto diferido o tardío sin alerta (I4);
  - zona no crítica sin alerta;
  - vehículo que deja de enviar con recepción reciente;
  - reloj del teléfono atrasado (no pasa a `offline`);
  - mismos identificadores al reprocesar.

  Verificar con `make test`.

## 2. Aplicación (`processor/application`)

- [x] 2.1 Puertos `UnitOfWork`, `VehicleTrackingRepository`, `ZoneLocator`, `DomainEventOutbox` y `Clock` en `application/ports.py`, con 3 métodos como máximo cada uno, y sus *fakes*. Ampliar `ProcessTelemetryBatch`: histórico, agrupar y ordenar por vehículo, unidad de trabajo, zonas, `apply`, guardar, outbox y *commit*; sin `if` de negocio. Pruebas en `tests/unit/processor/test_process_telemetry_batch.py`: un dato tardío no produce eventos; reprocesar el mismo lote deja el mismo estado y los mismos `event_id`; el histórico se guarda aunque la transacción del estado falle. Verificar con `make test` y `make lint-imports`.
- [x] 2.2 Caso de uso `SweepVehicleStates` en `application/use_cases/sweep_vehicle_states.py`: candidatos, agregados, `sweep`, guardar y outbox. Pruebas con `FixedClock` en `tests/unit/processor/test_sweep_vehicle_states.py`: `offline` tras 5 min de recepción y alerta para el vehículo que deja de enviar. Verificar con `make test`.

## 3. Base de datos

- [x] 3.1 Migración nueva `infra/db/migrations/versions/0002_fleet_tracking.py` con SQL explícito:
  - `fleet.zones` (GiST);
  - `fleet.vehicle_state` (con `stop_candidate_since`);
  - `fleet.stops` (índice único parcial de una abierta por vehículo);
  - `fleet.alerts` (`UNIQUE (alert_type, stop_id)`);
  - `fleet.outbox` (`seq` identidad, `event_id` único, índice parcial de pendientes);
  - los permisos de `processor_rw` y `verify_ro` según el diseño §9.

  Pruebas de integración en `tests/integration/test_migrations.py`:
  - tablas e índices presentes;
  - segunda detención abierta rechazada (I2);
  - segunda alerta de una detención rechazada (I3);
  - `processor_rw` escribe en `vehicle_state` y no en `zones`;
  - `verify_ro` no escribe en las tablas nuevas;
  - `downgrade 0001` funciona.

  Verificar con `make test-integration`.
- [x] 3.2 Semillas de zonas: `infra/db/seeds/zones.json` (3 críticas, 1 restringida y 1 depósito en Bogotá) y su carga idempotente. Prueba de integración en `tests/integration/test_seeds.py`: aplicar dos veces no duplica y los tipos son correctos. Verificar con `make test-integration`.

## 4. Infraestructura (`processor/infrastructure`)

- [x] 4.1 `PostgresUnitOfWork` y `PostgresVehicleTrackingRepository`: `get_many` con `FOR UPDATE` ordenado por `vehicle_id` y agregado inicial con la placa de `fleet.vehicles`; `save_many` con los *upserts* parametrizados. Pruebas de integración en `tests/integration/test_vehicle_tracking_repository.py`:
  - ida y vuelta del agregado;
  - detención abierta y cerrada;
  - alerta única (`ON CONFLICT`);
  - el consumidor y el *sweeper* a la vez sin actualización perdida.

  Verificar con `make test-integration`.
- [x] 4.2 `PostgisZoneLocator` (`ST_Covers` por lote con `unnest`). Prueba de integración en `tests/integration/test_zone_locator.py`: dentro de una zona, solapada (devuelve las candidatas; la severidad la decide el dominio) y fuera. Verificar con `make test-integration`.
- [x] 4.3 *Mappers* de los eventos de dominio a `vehicle-state-changed.v1` y `alert.v1`, con un mensaje de alerta generado por el servidor de 300 caracteres como máximo. Pruebas de contrato en `tests/contract/test_tracking_event_mappers.py`: cada evento valida contra su JSON Schema y el mensaje no contiene datos del dispositivo. Verificar con `make test`.
- [x] 4.4 Outbox: `PostgresDomainEventOutbox.add_many` (`ON CONFLICT (event_id) DO NOTHING`) y `OutboxRelay` (*advisory lock*, lectura por `seq`, productor `acks=all` con *timeout*, `published_at`, backoff si Kafka falla, limpieza a 24 h y log de error con pendientes de más de 5 min). Pruebas de integración en `tests/integration/test_outbox_relay.py`:
  - caída entre el *commit* y la publicación → se publica al arrancar con el mismo `event_id`;
  - Kafka caído → pendientes y luego publicados;
  - orden por vehículo y misma partición;
  - dos *relays* → solo uno publica.

  Verificar con `make test-integration`.

## 5. Consumidor, *sweeper* y arranque

- [x] 5.1 DLQ en `interfaces/kafka/consumer.py`: un mensaje que no cumple el contrato va a `telemetry.raw.dlq.v1` con los bytes originales y las cabeceras `error.stage`, `error.reason`, `original.partition` y `original.offset`. Confirmar solo cuando la DLQ confirme; si no está disponible, reintentar sin confirmar. La pausa queda solo para `StoreRejected`. Incluye la corrección de **N4**: `_rewind` salta las particiones no asignadas y captura `IllegalStateError`. Pruebas unitarias con *fakes* y de integración en `tests/integration/test_processor_consumer.py`:
  - inválido → DLQ y la partición sigue;
  - DLQ caída → sin confirmar ni perder;
  - partición revocada antes del `seek` → sin caída;
  - prueba de rebalanceo (AUD-012).

  Verificar con `make test` y `make test-integration`.
- [x] 5.2 Conexión en `bootstrap.py`:
  - unidad de trabajo, localizador, outbox y productor de DLQ;
  - tareas del *relay* (`OUTBOX_RELAY_INTERVAL_S`) y del *sweeper* (`SWEEP_INTERVAL_S`), con apagado ordenado;
  - `ProcessorSettings` con `STOP_*`, `STOP_ALERT_MINUTES`, `OFFLINE_AFTER_MINUTES`, `LIVE_THRESHOLD_S`, `SWEEP_INTERVAL_S`, `OUTBOX_*` y `KAFKA_TOPIC_*`, de donde salen `StopDetectionRules` y la política.

  Pruebas: `tests/unit/shared/test_config.py` (valores por defecto) y `tests/unit/processor/test_logging.py` (D5: cambios de estado y detenciones registrados sin coordenadas). Verificar con `make check`.

## 6. Entorno y simulador

- [x] 6.1 En `infra/docker-compose.yml`, `kafka-init` crea `vehicle.state-changed.v1` (12, 3 días), `alerts.v1` (6, 30 días) y `telemetry.raw.dlq.v1` (3, 14 días). Montar `infra/db/seeds/zones.json` en solo lectura en `k6` y añadir las variables nuevas a `.env.example`, sin valores reales. Verificar con `make up`, `make ps` (todo `healthy`) y que existan los tres tópicos.
- [x] 6.2 `tools/load/fleet.js` con `STOPPED_SHARE` (10 % por defecto): esos vehículos se detienen dentro de una zona crítica de `zones.json`, a menos de 1 km/h y a menos de 10 m. Actualizar `tools/load/README.md` con las consultas de detenidos y alertas. Verificar con el escenario manual de `fleet-simulation` "Vehículos detenidos en zona crítica" (`STOP_ALERT_MINUTES=2`).

## 7. Documentación

- [x] 7.1 `docs/05-data/data-model.md`: `fleet.outbox`, `stop_candidate_since` y los permisos nuevos. `docs/03-architecture/flows.md`: F2 con PostGIS (sin catálogo en memoria) y outbox, F3 con outbox. Verificar que no queden enlaces rotos y que el texto coincida con la migración `0002`.

## 8. Verificación final

- [x] 8.1 Ejecutar y mostrar `make check`, `make test-integration` y `openspec validate fleet-tracking-domain --strict`, todo en verde.
- [x] 8.2 Escenarios manuales con el sistema levantado (`STOP_ALERT_MINUTES=2`):
  - `fleet-simulation` "Vehículos detenidos en zona crítica";
  - un vehículo que deja de enviar pasa a `offline` en 5 a 6 min;
  - los eventos llegan a `vehicle.state-changed.v1` y `alerts.v1`, consumidos con `kafka-console-consumer`.

  Registrar los resultados en `openspec/changes/fleet-tracking-domain/verification.md`.

## Workflow follow-up

- `/review`: `architecture-guardian` (Opus), `streaming-resilience-reviewer` (Sonnet) y `security-reviewer` (Sonnet). El resultado va a `openspec/changes/fleet-tracking-domain/review.md`.
- `/audit-entry` para cada defecto de la IA.
- **Archivar en orden:** primero `walking-skeleton` (cuando pase la tarea 9.1) y después este change, porque sus deltas `MODIFIED` dependen de las specs de aquel. Luego, un solo commit.
