# Tasks

> Rutas de backend relativas a `services/backend/`. En cada tarea se escribe primero la prueba, que debe fallar, y después el código. Ninguna tarea supera las 300 líneas de cambio. Los *fakes* van en `tests/fakes/`.

## 1. Base compartida (`fleet.shared`)

- [x] 1.1 Configuración: `src/fleet/shared/config.py` (pydantic-settings; lee el entorno una sola vez y devuelve valores tipados). Prueba: `tests/unit/shared/test_config.py` (valores por defecto, variable obligatoria ausente → error claro). Verificar con `make test`.
- [x] 1.2 Logging JSON: `src/fleet/shared/logging.py` (biblioteca estándar; campos `ts`, `level`, `service`, `event`, `request_id`; descarta claves sensibles como `lat`, `lon`, `token` y `authorization`). Prueba: `tests/unit/shared/test_logging.py` (D5: un evento con coordenadas y token no las escribe). Verificar con `make test`.
- [x] 1.3 Reloj y reintentos: `src/fleet/shared/clock.py` (`SystemClock`, UTC), `tests/fakes/clock.py` (`FixedClock`) y `src/fleet/shared/resilience.py` (`retry_with_backoff`: base, máximo, jitter completo, `sleep` inyectable). Prueba: `tests/unit/shared/test_resilience.py` (esperas dentro del rango, respeta el máximo, se detiene ante una excepción no reintentable). Verificar con `make test`.
- [x] 1.4 Verificación del token de dispositivo: `src/fleet/shared/security.py` (`DeviceTokenVerifier`: solo `EdDSA`; `exp`, `aud` e `iss` obligatorios; devuelve `DeviceIdentity` con `device_id` y `vehicle_id`). Pruebas de abuso B1 en `tests/unit/shared/test_security.py`: `alg=none`, token vencido, `aud=fleet-dashboard`, firmado con otra clave, sin `vid` → rechazado; token válido → identidad correcta. Verificar con `make test` y `make lint-imports`.

## 2. Ingesta: dominio y aplicación

- [x] 2.1 Dominio: `src/fleet/ingestion/domain/` (value objects `VehicleId`, `DeviceId`, `EventTime`, `GeoPoint`; `PointValidationPolicy` con rangos, tolerancia de 5 min al futuro y ventana de 24 h, recibiendo el "ahora" como parámetro; motivos `out_of_range`, `future_timestamp`, `too_old`, `invalid_format`). Prueba: `tests/unit/ingestion/test_point_validation.py` (B3: límites exactos de cada regla). Verificar con `make test`.
- [x] 2.2 Caso de uso `AcceptTelemetryBatch` y puertos `EventPublisher` y `Clock` en `src/fleet/ingestion/application/` (aceptación parcial; si todos se rechazan → error de dominio; si la publicación falla → error de dominio `PublishUnavailable`; publica solo los aceptados, con la identidad del token). Pruebas con `tests/fakes/event_publisher.py` en `tests/unit/ingestion/test_accept_telemetry_batch.py`. Verificar con `make test`.
- [x] 2.3 *Mapper* de dominio a `telemetry-point.v1` en `src/fleet/ingestion/infrastructure/telemetry_point_mapper.py` (incluye `received_at` del reloj, `schema_version=1` y la clave `vehicle_id`). Prueba de contrato: `tests/contract/test_telemetry_point_mapper.py` (el mensaje valida contra `contracts/telemetry-point.v1.schema.json` con `jsonschema`). Verificar con `make test`.

## 3. Ingesta: HTTP y Kafka

- [x] 3.1 Esquemas HTTP en `src/fleet/ingestion/interfaces/http/schemas.py` (Pydantic con `extra="forbid"`, de 1 a 500 puntos). Prueba de contrato: `tests/contract/test_batch_schema.py` (cada ejemplo válido de `contracts/examples/` se acepta y cada inválido se rechaza, incluido `with-vehicle-id`). Verificar con `make test`.
- [x] 3.2 Middleware de límite de cuerpo en `src/fleet/ingestion/interfaces/http/body_limit.py` (cuenta bytes al leer y descomprime gzip de forma incremental, con un máximo de 1 MB). Pruebas de abuso B4 en `tests/unit/ingestion/test_body_limit.py`: 2 MB → 413, bomba gzip → 413 sin agotar memoria, gzip inválido → 400, `Content-Type` o `Content-Encoding` no soportado → 415. Verificar con `make test`.
- [x] 3.3 Router `POST /v1/telemetry/batches` y `GET /health`, dependencia de autenticación (`DeviceIdentity`), manejador `problem+json` con `request_id`, y cabeceras `nosniff`, `no-referrer` y `no-store` en `src/fleet/ingestion/interfaces/http/`. Pruebas de API en `tests/unit/ingestion/test_api.py`, con `httpx` sobre ASGI y *fakes*:
  - Pruebas de abuso:
    - B1: sin token, token inválido → 401.
    - B2: lote con `vehicle_id` → 422 y nada publicado.
    - B3: 501 puntos → 422.
    - B5: excepción forzada → 500 genérico sin traceback.
    - B6: cabeceras presentes en respuestas válidas y en errores.
  - Comportamiento: 202 con aceptación parcial; fallo de publicación → 503 con `Retry-After`; `/health` sin autenticación.

  Verificar con `make test`.
- [x] 3.4 `KafkaEventPublisher` en `src/fleet/ingestion/infrastructure/kafka_publisher.py` (aiokafka con `acks=all`, idempotente y timeout `KAFKA_PUBLISH_TIMEOUT_S`; propaga `traceparent` en las cabeceras) y conexión en `src/fleet/ingestion/bootstrap.py` (`lifespan` que abre y cierra el productor). Prueba de integración: `tests/integration/test_ingestion_kafka.py` (testcontainers: los puntos de un vehículo caen en la misma partición con clave `vehicle_id`; broker detenido → `PublishUnavailable`). Verificar con `make test-integration`.
- [x] 3.5 Logs de la ingesta. Prueba: `tests/unit/ingestion/test_logging.py` (D5: tras un lote aceptado y un fallo de autenticación, los logs no contienen coordenadas, token ni cuerpo, y sí `batch_id` y conteos). Verificar con `make test`.

## 4. Base de datos (`infra/db`)

- [x] 4.1 Alembic en `infra/db/migrations/` (`env.py` con SQLAlchemy y `psycopg`) y revisión inicial con SQL explícito:
  - extensiones `timescaledb` y `postgis`;
  - esquemas `telemetry` y `fleet`;
  - `fleet.vehicles` y `fleet.devices`;
  - `telemetry.telemetry_points` con PK `(vehicle_id, recorded_at)`, hypertable de 6 h, compresión a 7 días y retención a 90 días;
  - roles `processor_rw` y `verify_ro` como `NOLOGIN`, con permisos mínimos y `statement_timeout` (30 s y 60 s).

  Prueba de integración: `tests/integration/test_migrations.py` (testcontainers con TimescaleDB):
  - RNF-07: políticas e intervalo de *chunk* presentes.
  - D2: `verify_ro` no puede insertar.
  - D3: `statement_timeout` configurado.
  - `downgrade base` funciona.

  Verificar con `make test-integration`.
- [x] 4.2 `infra/db/bootstrap_roles.py` (habilita `LOGIN` y asigna las contraseñas desde los secretos montados con `psycopg.sql.Literal`) y semillas idempotentes en `infra/db/seeds/` (`SEED_VEHICLES` vehículos con un dispositivo cada uno, IDs `uuid5` deterministas y placas sintéticas). Prueba de integración: `tests/integration/test_seeds.py` (aplicar dos veces no duplica; los roles pueden conectarse). Verificar con `make test-integration`.

## 5. Procesador

- [x] 5.1 Dominio en `src/fleet/processor/domain/` (value objects `VehicleId`, `EventTime`, `ReceivedTime`, `GeoPoint` y entidad `TelemetryPoint`) y deserializador de `telemetry-point.v1` en `src/fleet/processor/interfaces/kafka/deserializer.py` (rechaza mensajes que no cumplen el contrato, con motivo). Pruebas: `tests/unit/processor/test_deserializer.py` (mensaje válido, sin `vehicle_id`, con campo extra). Verificar con `make test`.
- [x] 5.2 Caso de uso `ProcessTelemetryBatch` y puerto `TelemetryHistory` (`append_many`) en `src/fleet/processor/application/` (en este change solo persiste; devuelve los conteos de insertados y duplicados). Prueba con `tests/fakes/telemetry_history.py` en `tests/unit/processor/test_process_telemetry_batch.py` (un duplicado no duplica). Verificar con `make test`.
- [x] 5.3 `PostgresTelemetryHistory` en `src/fleet/processor/infrastructure/postgres_telemetry_history.py` (un `INSERT … SELECT FROM unnest(...) ON CONFLICT DO NOTHING` por lote, parametrizado). Prueba de integración: `tests/integration/test_telemetry_history.py` (mismo lote dos veces → una fila por punto; `recorded_at` y `received_at` se conservan en UTC). Verificar con `make test-integration`; D1 con `make lint` (ruff S608).
- [x] 5.4 Consumidor en `src/fleet/processor/interfaces/kafka/consumer.py`:
  - `getmany(500, 200 ms)` y `enable_auto_commit=False`.
  - Commit de las particiones procesadas tras persistir.
  - Pausa y log (partición, offset y motivo) ante un mensaje que no cumple el contrato.
  - Reintento con backoff si la base de datos falla, sin confirmar.
  - Lote en curso terminado y confirmado al recibir `SIGTERM`.

  Prueba de integración: `tests/integration/test_processor_consumer.py`:
  - Reinicio a mitad de lote → sin pérdidas ni duplicados.
  - Mensaje inválido → partición pausada y log sin contenido.
  - Base de datos caída y recuperada → todo persistido.

  Verificar con `make test-integration`.
- [x] 5.5 `/health` del procesador y conexión en `src/fleet/processor/bootstrap.py` (pool de asyncpg de 2 a 4 conexiones, consumidor y servidor de salud en el mismo proceso, cierre ordenado). Prueba: `tests/unit/processor/test_health.py` y `tests/unit/processor/test_logging.py` (D5: los conteos y la duración se registran sin coordenadas). Verificar con `make test` y `make lint-imports`.

## 6. Aprovisionamiento de dispositivos

- [x] 6.1 `scripts/provision_devices.py`, fuera de `src/`. Tiene dos modos:
  - Un dispositivo: lo usa `make device-token DEVICE= VEHICLE=`.
  - Masivo: escribe `secrets/k6-device-tokens.json`; lo usa `make load-tokens`.

  Lee la clave privada de `secrets/` y comprueba en la base de datos (rol `verify_ro`) que el dispositivo pertenece al vehículo. Actualiza en el `Makefile` los objetivos `device-token` y `load-tokens`. Pruebas en `tests/unit/scripts/test_provision_devices.py`:
  - El token emitido lo acepta `DeviceTokenVerifier`.
  - Un dispositivo desconocido o de otro vehículo → sin token.
  - `git check-ignore` confirma que el archivo de tokens está ignorado.

  Verificar con `make test` y comprobando que `make keys` crea dos pares distintos con permisos `600`.

## 7. Contenedores y entorno local

- [x] 7.1 Fijar las versiones de las imágenes, verificando en sus registros las etiquetas de `apache/kafka`, `timescale/timescaledb-ha` (pg17, con PostGIS), `python:3.13-slim` y `grafana/k6`. Registrarlas en `docs/03-architecture/local-environment.md`. Verificar con `docker pull` de cada etiqueta.
- [x] 7.2 `services/backend/Dockerfile` multi-stage, con *targets* `service` (solo `src/`, sin el grupo `migrate`) y `migrator` (grupo `migrate` e `infra/db/`), usuario no root con UID fijo. Verificar:
  - `docker build` de ambos *targets*.
  - I1: `docker run --rm <imagen> id -u` distinto de 0.
  - La imagen `service` no contiene `scripts/` ni Alembic.
- [x] 7.3 `infra/docker-compose.yml` con:
  - Servicios: `kafka` (KRaft, sin creación automática de tópicos, `-Xmx512m`), `kafka-init` (`telemetry.raw.v1` con 12 particiones y 7 días), `db`, `db-migrate`, `ingestion`, `processor` y `k6` en el perfil `load`.
  - Healthchecks y `depends_on` con `service_healthy`.
  - Redes `backend` y `edge`.
  - Puertos en `127.0.0.1` y `INGESTION_BIND` para la ingesta.
  - Secretos por archivo, `read_only`, `cap_drop` y límites de memoria.

  Actualizar `.env.example` con las variables nuevas, sin valores reales. Verificar con `make up` y `make ps` (todo `healthy`).
- [x] 7.4 Pruebas de abuso del entorno en `tests/system/test_local_environment.sh`, ejecutadas contra el sistema levantado:
  - D4 e I4: todos los puertos publicados en `127.0.0.1`.
  - I3: `ingestion` sin credenciales de base de datos; ningún contenedor contiene la clave privada de dispositivos.
  - I1: ningún servicio propio se ejecuta como root.
  - Tópicos: publicar en un tópico inexistente falla.

  Verificar ejecutando el script y mostrando su salida.

## 8. Simulador de flota

- [x] 8.1 `tools/load/fleet.js`:
  - Un usuario virtual por vehículo semilla.
  - Rutas en Bogotá.
  - UUIDv7 propio en JavaScript.
  - `VUS`, `INTERVAL_S`, `POINTS_PER_BATCH` y `DURATION` configurables.
  - Umbrales: p95 < 300 ms y `http_req_failed` < 1 %.
  - `handleSummary` que escribe `tools/load/results/summary.json`.

  Añadir `tools/load/README.md` con la consulta SQL de verificación y actualizar el objetivo `load` del `Makefile`. Verificar:
  - `make load-tokens` y `make load` terminan con código 0.
  - Escenario manual de `fleet-simulation`: el conteo SQL coincide con los aceptados del resumen y no hay `(vehicle_id, recorded_at)` repetidos.

## 9. Integración continua

- [ ] 9.1 `.github/workflows/backend-ci.yml`:
  - Filtros de rutas `services/backend/**`, `contracts/**`, `openspec/**` y `Makefile`.
  - `permissions: contents: read`.
  - Acciones fijadas por SHA, verificado en el repositorio de cada acción.
  - Node 22.20 o superior y la CLI de OpenSpec 2.3.0.
  - *Job* `check` con `make check` y *job* `integration` con `make test-integration`.

  Verificar:
  - Validar la sintaxis del YAML.
  - Revisar que no queden `uses:` sin SHA.
  - En el primer push, comprobar que ambos *jobs* pasan.

## 10. Verificación final

- [x] 10.1 Ejecutar y mostrar la salida de `make check` (ruff, mypy, import-linter, pytest y `spec-check`), `make test-integration` y `openspec validate walking-skeleton --strict`, todo en verde.
- [x] 10.2 Ejecutar los escenarios manuales de `local-environment` ("Máquina limpia, paso a paso", "Puertos publicados") y de `fleet-simulation` ("Verificación tras la carga"), y registrar el resultado.

## Workflow follow-up

- `/review`: `architecture-guardian` (Opus), y `streaming-resilience-reviewer` y `security-reviewer` (Sonnet). El resultado queda en `openspec/changes/walking-skeleton/review.md`.
- `/audit-entry` para cada defecto de la IA encontrado.
- `/openspec-archive-change` con aprobación, y después un solo commit con el código, el change archivado y las specs.
