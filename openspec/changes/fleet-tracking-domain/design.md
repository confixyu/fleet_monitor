# Design

## Context

La motivación está en `proposal.md` y el comportamiento en `specs/`.

**Estado actual (tras `walking-skeleton`):** el procesador tiene `ProcessTelemetryBatch`, que solo persiste en la hypertable a través del puerto `TelemetryHistory`. El consumidor (`interfaces/kafka/consumer.py`) ya resuelve:
- el commit tras persistir;
- la clasificación de errores por SQLSTATE;
- la pausa de particiones con `/health` degradado;
- la pertenencia al grupo durante caídas de la base de datos.

Los value objects `VehicleId`, `DeviceId`, `EventTime`, `ReceivedTime` y `GeoPoint` existen en `processor/domain/values.py`. La migración `0001` crea `fleet.vehicles`, `fleet.devices`, la hypertable y los roles, y no se modifica (regla del *hook*).

**Restricciones:**
- El modelo de dominio está fijado en `docs/03-architecture/domain-design.md` (agregado, I1–I6, eventos y puertos) y las reglas en `docs/05-data/stream-processing.md`.
- Los contratos `vehicle-state-changed.v1` y `alert.v1` no cambian. Ambos exigen `plate`.
- Postgres primero, sin librerías de geometría en Python.
- El usuario decidió: **outbox transaccional, entrega al menos una vez**.

## Goals / Non-Goals

**Goals:**
- **Lógica de negocio solo en el agregado y en las políticas.** El caso de uso orquesta; un `if` de negocio en el caso de uso es un hallazgo.
- **Reproceso sin efectos dobles.** Reprocesar cualquier lote produce el mismo estado, las mismas detenciones, las mismas alertas y los mismos identificadores de evento.
- **Eventos fiables.** Ningún cambio de estado ni alerta guardado queda sin publicar.

**Non-Goals:**
- Exponer el estado por API, que es del change 3.
- Más tipos de alerta. `AlertPolicy` queda abierta a extensión (OCP), pero solo se implementa una.
- Replicar el outbox en varios *relays* a la vez: hay uno activo por *advisory lock*.

## Decisions

### 1. Agregado `VehicleTracking` y su estado
- **Ubicación y estado:** `processor/domain/tracking.py`. Guarda `vehicle_id`, `plate`, `status`, `last_location`, `last_seen_at` (`EventTime`), `last_received_at` (`ReceivedTime`), `speed_kmh`, `current_zone` (`ZoneRef` o `None`), una candidata a detención (`stop_anchor`, `stop_candidate_since`) y `open_stop` (`OpenStop`, inmutable: `StopId`, ancla, `started_at`, zona y `raised: frozenset[AlertType]`, que guarda I3 por tipo de alerta). El estado es **privado** y se lee con propiedades de solo lectura. Se crea con `VehicleTracking.initial` o se rehidrata con `VehicleTracking.restore`, que valida las invariantes y lanza `InconsistentTracking`.
- **Métodos:** `apply(point, zones, config, policies)` devuelve `ApplyOutcome(kind, events)`, con la clasificación del punto. `sweep(now: ReceivedTime, config, policies)` devuelve `list[DomainEvent]`: marca `offline` por hora de recepción y, si el último punto aplicado fue en vivo (I4), evalúa las alertas; un vehículo en silencio no alerta. Toda la conversión de la hora del servidor a hora del evento (I6) vive ahí. `_evaluate_alerts(now, policies)` (privado: solo lo llaman `apply` y `sweep`) aplica I3 por tipo. La condición «el último punto fue en vivo» se deduce de `last_received_at − last_seen_at ≤ live_threshold`, que ya se guarda (no hay columna nueva).
- **Eventos de dominio:** `VehicleStateChanged` (cubre movimiento, cambio de estado y de zona; su `event_id` es un `StateEventId`, y expone `is_status_change`), `StopStarted`, `StopEnded` y `AlertRaised` (genérico: `alert_type`, `severity`, …).
- **Clasificación del punto:** `classify(point, last_seen_at, live_threshold)` → `LATE`, `DEFERRED` o `LIVE`. Es una función de dominio pura. El agregado la usa para I1 e I4.
- **Reglas y política:** `StopDetectionRules` es un value object con los 5 umbrales. `AlertPolicy` es un `Protocol` (`alert_type` y `evaluate(tracking, now) -> AlertRaised | None`): la política decide y construye su evento. Tiene una implementación, `ProlongedStopInCriticalZone(alert_after)`, que incluye el chequeo de zona crítica; una alerta nueva es una política nueva, sin tocar `apply` ni `sweep` (OCP). `TrackingConfig` comprueba que `offline_after > live_threshold`.
- **Alternativa descartada:** reglas en el caso de uso o en SQL. Producen un modelo anémico (antipatrón de `domain-design.md` §6).

### 2. Identificadores deterministas (`uuid5`)
- **Cómo:** `StopId = uuid5(NS, f"{vehicle_id}:{started_at}")`, `AlertId = uuid5(NS, f"{stop_id}:{alert_type}")` y `event_id` del cambio de estado = `uuid5(NS, f"{vehicle_id}:{last_seen_at}:{status}:{zone_id}")`.
- **Por qué:** si se reprocesa un lote, se generan los mismos identificadores. Así `ON CONFLICT`, `UNIQUE (alert_type, stop_id)` y la deduplicación de los consumidores funcionan sin estado extra.
- **Regla del dominio:** `uuid5` es determinista, así que no infringe la prohibición de `uuid4` y `random` en el dominio.
- **Alternativa descartada:** inyectar un `IdGenerator` aleatorio. Un reproceso crearía detenciones y alertas con identificadores nuevos y duplicaría eventos que los consumidores no podrían deduplicar.

### 3. Caso de uso `ProcessTelemetryBatch` y unidad de trabajo
- **Pasos del caso de uso:**
  1. `history.append_many(points)`: sin cambios, fuera de la transacción del estado.
  2. Agrupa los puntos por vehículo y los ordena por `recorded_at`.
  3. `zones = await zone_locator.locate_many(new_points)`, **antes** de abrir la transacción (no retiene bloqueos) y emparejado por índice con los puntos.
  4. Abre `async with uow:`.
  5. `trackings = await uow.trackings.get_many(vehicle_ids)`.
  6. Para cada punto, `tracking.apply(...)`; el resumen sale de los `ApplyOutcome`.
  7. `uow.trackings.save_many(...)`.
  8. `uow.outbox.add_many(events)`.
  9. *Commit*.
- **Nuevos puertos en `application/ports.py`**, de 3 métodos como máximo:
  - `UnitOfWork`: `__aenter__`/`__aexit__`, y las propiedades `trackings` y `outbox`.
  - `VehicleTrackingRepository`: `get_many`, `save_many` y `find_sweep_candidates`.
  - `ZoneLocator`: `locate_many`.
  - `DomainEventOutbox`: `add_many`.
  - `Clock`: `now() -> ReceivedTime` (la hora del servidor como value object; `ServerClock` adapta el reloj del sistema).
  - `UnitOfWork` es una fábrica por transacción: crea el repositorio y el outbox sobre la conexión que abre (excepción acotada a DI3, documentada en su docstring).
- **Orden respecto al histórico:** el histórico se guarda antes y aparte de la transacción del estado. Si la transacción del estado falla, el reproceso encuentra el histórico ya guardado (`ON CONFLICT`) y vuelve a aplicar los puntos al estado, que no avanzó. Así no hay pérdida ni doble aplicación.

### 4. Repositorio por agregado con bloqueo de fila
- **Lectura:** `PostgresVehicleTrackingRepository.get_many` lee `vehicle_state`, la detención abierta y la placa con `SELECT … FOR UPDATE`, ordenado por `vehicle_id` para evitar *deadlocks* (ver la spec "Actualización concurrente sin pérdidas"). Si un vehículo no tiene fila de estado, antes de crear el agregado inicial toma `pg_advisory_xact_lock(hashtext(vehicle_id::text))` y vuelve a leer: dos consumidores no pueden crear a la vez detenciones distintas para el mismo vehículo nuevo. Un estado guardado que rompe las invariantes se informa como `StoreRejected` (error de datos). `save_many` comprueba con `RETURNING` que se escribieron todos los estados; si la guarda descartó alguno, lanza `StoreRejected(STATE_NOT_WRITTEN)` y la transacción se revierte. `InconsistentTracking` queda solo para el dominio (un error suyo es un fallo de programación): el consumidor no lo captura.
- **Escritura:** `save_many` hace el `UPSERT` de `vehicle_state`, el `INSERT`/`UPDATE` de `stops` y el `INSERT … ON CONFLICT (alert_type, stop_id) DO NOTHING` de `alerts`. Todo en la misma transacción, con SQL parametrizado y `unnest` donde aplique.
- **Alternativa descartada:** repositorios por tabla (antipatrón).

### 5. Zonas con PostGIS por lote
- **Cómo:** una consulta por lote (`stream-processing.md` §4) con `ST_Covers` sobre el índice GiST y `unnest` de coordenadas. La prioridad de severidad la aplica el dominio (`ZoneRef.severity`).
- **Conflicto en la documentación:** `flows.md` F2 dibuja un "catálogo de zonas en memoria", que contradice `stream-processing.md` §4. Se elige **PostGIS**: no requiere librería geométrica (Postgres primero) y las zonas cambian sin reiniciar el proceso. `flows.md` F2 se corrige en este change.
- **Alternativa descartada:** cargar los polígonos en memoria con una librería geométrica, que sería una dependencia nueva no aprobada.

### 6. Outbox transaccional y *relay*
- **Tabla:** `fleet.outbox` con `seq BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY`, `event_id UUID UNIQUE`, `topic`, `partition_key UUID`, `payload JSONB`, `created_at` y `published_at` (nulo mientras está pendiente), más `failed_at` y `last_error` (cuarentena, migración `0003`), los índices parciales de la migración `0004` y un índice parcial `WHERE published_at IS NULL AND failed_at IS NULL`.
- **Escritura:** `uow.outbox.add_many` inserta con `ON CONFLICT (event_id) DO NOTHING`, porque un reproceso genera los mismos `event_id`. Los *mappers* de `infrastructure` traducen el evento de dominio al JSON del contrato antes de insertar, de modo que el dominio no conoce el contrato.
- **`OutboxRelay`** (en `infrastructure`):
  - Tras cada lote confirmado, cada `OUTBOX_RELAY_INTERVAL_S` (1 s) y al arrancar, toma `pg_try_advisory_lock`. Solo publica un *relay* a la vez, para conservar el orden por vehículo.
  - Lee hasta `OUTBOX_BATCH` (500) pendientes ordenados por `seq`, los publica con el productor (`acks=all`, idempotente, clave `partition_key`, *timeout*) y marca `published_at`.
  - **Orden en los reintentos (M11):** el lote se resuelve en orden de `seq`. Se marcan las filas hasta el primer fallo transitorio y el resto queda pendiente: el reintento sigue desde la fila fallida. Límite conocido: las filas posteriores ya enviadas pueden volver a salir (duplicados con el mismo `event_id`), por eso los consumidores deduplican.
  - **Cuarentena (M10):** los errores permanentes del broker (`MessageSizeTooLargeError`, `RecordTooLargeError`) ponen `failed_at` y `last_error` (solo el tipo de error, nunca el payload) y un log de error; la fila sale de la cola y el resto sigue. Un error transitorio nunca pone en cuarentena, y tras el primero no se decide nada más en esa pasada. Las filas en cuarentena no se purgan: las revisa una persona. `InvalidTopicError` **no** es permanente: el nombre del tópico sale de la configuración y no de la fila, así que un tópico inexistente fallaría con todas. Es un fallo de ciclo: no se pone nada en cuarentena, la cola se bloquea hasta que el tópico exista y el ciclo cuenta para `failing_workers` en `/health`. Para que casi nunca ocurra, al arrancar el procesador comprueba con `producer.partitions_for` (metadatos de aiokafka 0.15) que existen `KAFKA_TOPIC_*` y el de la DLQ; si falta alguno, es un error de arranque y el proceso sale.
  - **Hueco conocido (cuarentena y orden):** un evento en cuarentena no se publica nunca, y los siguientes del mismo vehículo sí, en orden pero sin él. Es la contrapartida de que un evento imposible de enviar no bloquee la ingesta de toda la flota. Queda a la vista: log de error al ponerlo, `/health` en `degraded` con `quarantined_outbox_rows` (el bucle lo recuenta cada `OUTBOX_PURGE_INTERVAL_S`, con un índice parcial) y la fila intacta en la base de datos para revisarla a mano. Escenario «Evento en cuarentena» de la spec `fleet-events`.
  - Si Kafka falla, no marca lo no confirmado y reintenta con backoff creciente y **sin límite de intentos**: el outbox es el buffer, nada se pierde y el consumo de telemetría sigue; rendirse dejaría el proceso vivo sin publicar y apagarlo detendría la ingesta por algo que se cura solo. La señal para una persona es el log de error de pendientes de más de 5 min.
  - El bucle (publicar, purgar, esperar) vive en `interfaces/scheduler/outbox_loop.py`; el *relay* solo publica y purga. El consumidor activa un `asyncio.Event` tras guardar cada lote (m19) y el bucle despierta sin esperar al sondeo.
  - Al apagar, el bucle termina su pasada y sale sin más. El último intento de publicar lo hace `bootstrap` con `flush()` **después** de que el consumidor termine su lote (lo que ese lote registra sale ahora, no al siguiente arranque), con *timeout* corto (`SHUTDOWN_PUBLISH_TIMEOUT_S`, 3 s). Un único plazo (`SHUTDOWN_DEADLINE_S`) cuenta desde la señal de parada y cubre todo el apagado; cada paso tiene además su tope (decisión 11).
- **Señal de bucle que falla siempre:** cada bucle (relay y *sweeper*) cuenta sus ciclos fallidos seguidos y el primer ciclo correcto la reinicia; con `WORKER_FAILURE_THRESHOLD` (10, unos 5 min en el *sweeper*) fallos seguidos `/health` responde `503 {"status": "degraded", "failing_workers": [...]}`. Un *worker* o consumidor muerto sigue dando `unavailable` y las particiones pausadas se reportan a la vez.
- **Limpieza (M8):** el propio *relay* borra, con `purge_published` y cada `OUTBOX_PURGE_INTERVAL_S` (60 s), las filas publicadas hace más de `OUTBOX_RETENTION_HOURS` (**6**, antes 24; cálculo en la decisión 11), **por lotes**: `DELETE … WHERE seq IN (SELECT seq … WHERE published_at IS NOT NULL AND published_at < now() - $1 AND failed_at IS NULL ORDER BY published_at LIMIT $2)`, en bucle, con `OUTBOX_PURGE_BATCH` (10.000) filas por sentencia y un tope de `OUTBOX_PURGE_MAX_ROWS` (100.000) por pasada. Filtra y ordena por `published_at` con el índice parcial `outbox_published_idx` (migración `0004`): lee solo las filas que borra, sin recorrer las pendientes. No la hace el *sweeper*. Nunca toca las pendientes ni las de cuarentena. Es una tabla normal; la regla "retención con políticas, nunca `DELETE`" aplica a las hypertables.
- **Commit de offsets:** el consumidor confirma después del *commit* de la base de datos, no de la publicación. El outbox es la garantía.
- **Alternativa descartada:** publicar directamente tras el *commit* (mejor esfuerzo, descartado por el usuario) o antes del *commit* (eventos de un estado que podría no persistirse).

### 7. *Sweeper* (`SweepVehicleStates`)
- **Dónde corre:** una tarea `asyncio` dentro del procesador, cada `SWEEP_INTERVAL_S` (30 s).
- **Exclusión mutua:** en una transacción toma `pg_try_advisory_xact_lock`. Si no lo consigue, salta el ciclo.
- **Candidatos:** `find_sweep_candidates(now, offline_after)` devuelve, con `FOR UPDATE SKIP LOCKED`, un **superconjunto neutro**: vehículos que no están `offline` y que están en silencio (`last_received_at < now − offline_after`) o tienen una detención abierta. Va ordenado por `last_received_at` y limitado a 500 por ciclo (lo mismo que bloquea un lote del consumidor). No repite ninguna regla de alerta ni conoce `alert_after`. Un vehículo cuyo estado guardado es inválido se excluye con un log, sin abortar el ciclo.
- **Decisión:** carga los agregados y llama a `tracking.sweep(now, config, policies)`. **La decisión final la toma el agregado**; el caso de uso solo guarda los que produjeron eventos.
- **Persistencia:** guarda y escribe en el outbox en la misma transacción.
- **Concurrencia:** `SKIP LOCKED` evita esperar a las filas que el consumidor tiene bloqueadas; se reintentan en el siguiente ciclo.

### 8. DLQ para mensajes que no cumplen el contrato
- **Envío:** el consumidor envía a `telemetry.raw.dlq.v1` el mensaje original (bytes) con las cabeceras `error.stage`, `error.reason`, `original.partition` y `original.offset`. Usa un productor `acks=all` construido en `bootstrap`.
- **Orden de confirmación:** confirma el offset solo después de que la DLQ confirme. Si la DLQ no está disponible, se reintenta sin confirmar, igual que con la base de datos caída.
- **Valores especiales (m20):** un *tombstone* se envía vacío con `original.tombstone=true`. Si el broker rechaza un valor por tamaño (`MessageSizeTooLargeError`), es definitivo: se envía truncado a 512 KB con `original.truncated=true` y `original.sha256` del original (y, si ni así cabe, sin valor), sin reintento infinito.
- **Motivo (m22):** el nombre de un campo extra se sustituye por `<extra-field>`.
- **Conflictos del estado (M9):** un 23505 o 23503 de `vehicle_state`, `stops`, `alerts` u `outbox` se distingue por la tabla del error (`StoreConflict`, subtipo de `StoreRejected`) y el consumidor lo reintenta `CONSUMER_CONFLICT_RETRIES` (5) veces con espera antes de pausar. El resto de las clases 22 y 23 sigue pausando. Un estado guardado inválido (`INVALID_STORED_STATE`) y una escritura que la guarda descartó (`STATE_NOT_WRITTEN`) también son `StoreRejected`, con esa etiqueta en lugar del SQLSTATE: pausan y se registran. El consumidor solo captura `StoreRejected`.
- **Lo que no cambia:** la pausa queda solo para `StoreRejected` (antes `HistoryRejected`) (errores de datos de la base de datos, clases 22 y 23), que sigue reflejándose en `/health`.

### 9. Migraciones `0002`, `0003` y `0004`, semillas y permisos
- **Migración nueva `0002_fleet_tracking.py`:** crea `fleet.zones`, `fleet.vehicle_state` (con `stop_candidate_since`, además de lo que define `data-model.md` §2.3), `fleet.stops` (índice único parcial de una abierta por vehículo), `fleet.alerts` (`UNIQUE (alert_type, stop_id)`) y `fleet.outbox`.
- **Permisos de `processor_rw`:** `SELECT, INSERT, UPDATE` sobre `vehicle_state`, `stops` y `alerts`; `SELECT` sobre `zones`; `SELECT, INSERT, UPDATE, DELETE` sobre `outbox`. `verify_ro` lee las tablas nuevas.
- **Migración `0003_outbox_quarantine_and_grants.py` (revisión):** añade `failed_at` y `last_error` a `outbox` y rehace el índice de pendientes (`published_at IS NULL AND failed_at IS NULL`); índice `alerts (stop_id)`; retira `UPDATE` sobre `alerts` a `processor_rw` y limita su `UPDATE` en `outbox` a `(published_at, failed_at, last_error)`.
- **Migración `0004_outbox_purge_indexes.py`:** dos índices parciales de `outbox`: `outbox_published_idx (published_at) WHERE published_at IS NOT NULL`, para la purga, y `outbox_quarantined_idx (failed_at) WHERE failed_at IS NOT NULL`, para contar la cuarentena en `/health` sin recorrer la tabla. Prueba de integración: existen, el *downgrade* los quita y `EXPLAIN` de la consulta de purga usa el primero.
- **Aislamiento por ciclo (M6):** el *sweeper* y el bucle del *relay* capturan y registran el error de cada ciclo (`*_failed`, solo el tipo y el SQLSTATE), esperan con backoff creciente y siguen. El proceso solo se apaga por errores de arranque o de configuración y por la muerte del consumidor.
- **Semillas:** zonas en `infra/db/seeds/zones.json`, con 3 críticas, 1 restringida y 1 depósito en Bogotá. Es la fuente única de los polígonos: la cargan las semillas y la lee el simulador montada en solo lectura, para que los vehículos detenidos caigan dentro de una zona crítica.
- **Kafka:** `kafka-init` crea `vehicle.state-changed.v1` (12 particiones, 3 días), `alerts.v1` (6, 30 días) y `telemetry.raw.dlq.v1` (3, 14 días), como en `data-model.md` §4.

### 10. Corrección de N4
`_rewind` salta las particiones que ya no están en `assignment()` y captura `IllegalStateError` con un log. Lleva una prueba unitaria con el *fake*.

### 11. Dimensionamiento (regla AUD-001)
- **Bloqueos por lote:** un lote de 500 puntos toca como máximo 500 vehículos. Con 1.000 puntos/s y 12 particiones son unos 83 puntos/s por partición, es decir, un lote de hasta 500 cada 0,5 s. Bloquear hasta 500 filas de `vehicle_state` dentro de una transacción de unos 50 ms es aceptable. El *sweeper* usa `SKIP LOCKED` y no espera.
- **Volumen del outbox:** en el peor caso, un evento por punto: 1.000 eventos/s ≈ 3,6 M filas/h si Kafka cae una hora. Unos 500 B por fila ≈ 1,8 GB/h. Por eso el *relay* drena 500 por iteración sin espera mientras haya pendientes (unos 5.000/s con `acks=all` en local) y la limpieza mantiene la tabla acotada en operación normal.
- **Retención y purga del outbox (M8):** el peor caso es 1 evento por punto a 1.000 puntos/s = 86,4 M filas/día × ~500 B ≈ 43 GB/día, que un volumen local no aguanta con 24 h; con **6 h** son 21,6 M filas (~11 GB) en el peor caso y ~0,2 M (~110 MB) con un cambio de estado cada ~100 puntos. Una fila publicada solo es evidencia (Kafka conserva el evento 3 y 30 días). Un único `DELETE` de 3,6 M filas (la cola de una hora de caída de Kafka) tarda minutos a ~50.000 filas/s y supera el *timeout* de 10 s; un lote de 10.000 tarda ~0,2 s y 100.000 por pasada (~2 s) son 1,7× el ritmo del peor caso (60.000/min), así que la purga alcanza.
- **Apagado:** `stop_grace_period` del procesador **50 s**. Peor caso, cada paso en su tope: consumidor, *sweeper* y *relay* terminan a la vez, así que cuenta el más largo, un lote en curso (acquire 10 s + sentencia 10 s) = 20 s; último intento de publicar, tras el consumidor, 3 s; cuatro cierres de 5 s (servidor de salud, consumidor, productor y pool) = 20 s. Total 43 s (con todo respondiendo, 8 s o menos). Un plazo único de 45 s (`SHUTDOWN_DEADLINE_S`) desde la señal de parada protege esa suma: un paso que empieza tarde recibe solo lo que queda. Los 5 s hasta los 50 s son para que el intérprete salga antes del SIGKILL. Lo que se cancela por el tope (un lote a medias) no se pierde: el consumidor no confirmó y se vuelve a leer, y el outbox conserva lo pendiente.
- **Ritmo del *sweeper*:** a 30 s, un vehículo pasa a `offline` como mucho 5 min + 30 s después de su última recepción, dentro de RF-10. La alerta por *sweeper* llega con hasta 30 s de retraso, frente al objetivo de 3 s de RF-08 para el camino en vivo.

## Risks / Trade-offs

- **[Riesgo] El outbox crece sin límite si Kafka cae mucho tiempo.** → Mitigación: el *relay* drena a ritmo alto al volver. Un log de error periódico cuando hay pendientes de más de 5 min. Cálculo en la decisión 11.
- **[Deuda] Un vehículo con estado guardado inválido ocupa una plaza del *sweeper* en cada ciclo.** El *sweeper* lo excluye con un log de error (`sweep_candidate_excluded`) sin abortar el ciclo, pero sigue siendo candidato: cuenta contra el tope de 500 por ciclo y deja un log de error cada 30 s hasta que una persona corrija el estado. No hay marca de cuarentena para vehículos; se asume porque es un caso de datos corruptos, no de operación normal.
- **[Riesgo] *Deadlocks* entre el consumidor y el *sweeper*.** → Mitigación: el orden de bloqueo es siempre por `vehicle_id` y el *sweeper* usa `SKIP LOCKED`. Prueba de integración con los dos a la vez.
- **[Compromiso] Entrega de eventos al menos una vez.** → Los consumidores (change 3) deben deduplicar por `event_id` o `alert_id`. Queda escrito en la spec `fleet-events`.
- **[Riesgo] Los deltas `MODIFIED` de `telemetry-history` y `fleet-simulation` no se pueden archivar antes que `walking-skeleton`.** → Mitigación: archivar `walking-skeleton` primero (pendiente de la tarea 9.1).
- **[Compromiso] Un solo *relay* activo a la vez.** → Conserva el orden por vehículo. El rendimiento calculado basta para la escala de diseño.
- **[Riesgo] Las coordenadas de las zonas semilla y las rutas del simulador pueden no coincidir.** → Mitigación: `zones.json` es la fuente única para ambos.

## Migration Plan

- **Despliegue:** la migración `0002` se aplica en `db-migrate` con `make up`. Es solo aditiva: tablas, índices y permisos nuevos.
- **Reversión:** `alembic downgrade 0001` elimina las tablas nuevas y retira los permisos. Los tópicos nuevos se pueden borrar a mano.

## Open Questions

- **Polígonos exactos de las zonas semilla:** son datos sintéticos alrededor de puntos de Bogotá y se fijan al implementar. No cambian el diseño.
