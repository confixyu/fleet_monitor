# Design

## Context

Motivación y alcance en `proposal.md`; comportamiento esperado en `specs/`. Estado actual: `services/backend` solo tiene el esqueleto de paquetes (4 módulos × 4 capas + `bootstrap.py` vacíos), `pyproject.toml` con las dependencias aprobadas y `make check` en verde. No existen Compose, migraciones, Dockerfile ni `tools/load`.

Restricciones que guían el diseño:
- Clean Architecture con inyección de dependencias manual en `bootstrap.py` (ADR-018).
- Kafka con commit solo tras persistir (ADR-003).
- Hypertable con *chunks* de 6 h (ADR-004).
- JWT EdDSA por dispositivo (ADR-017).
- Contratos `telemetry-batch.v1` y `telemetry-point.v1` sin cambios (ADR-012).
- Postgres primero.
- Todo en Docker Compose local (ADR-015).

## Goals / Non-Goals

**Goals:**
- Dejar en su lugar definitivo las piezas que los changes siguientes extienden: el caso de uso `ProcessTelemetryBatch`, el puerto `TelemetryHistory` y `fleet.shared` (config, logging, reloj, seguridad y reintentos). Así el change 2 agrega reglas sin mover estructura.
- Que cada control Must del alcance (B1–B6, D1–D5, I1, I3, I4) tenga su prueba de abuso.

**Non-Goals:**
- Modelar el agregado `VehicleTracking`, que es del change 2. Aquí el dominio del procesador solo tiene los value objects y la entidad del punto.
- Exportar métricas Prometheus u OpenTelemetry. Solo se propaga `traceparent` en las cabeceras de Kafka.

## Decisions

### 1. Capas y piezas por módulo

| Módulo | domain | application (casos de uso y puertos) | infrastructure | interfaces |
|---|---|---|---|---|
| `fleet.shared` | — | — | `config` (pydantic-settings, lee `os.environ` una sola vez), `logging` (JSON con la biblioteca estándar), `clock` (`SystemClock`), `security` (`DeviceTokenVerifier` con PyJWT), `resilience` (`retry_with_backoff` con jitter y límite) | — |
| `ingestion` | Value objects (`VehicleId`, `DeviceId`, `EventTime`, `GeoPoint`) y `PointValidationPolicy`: rangos, ventana de 24 h y tolerancia de 5 min al futuro; sin I/O y con el instante actual como parámetro | `AcceptTelemetryBatch`; puertos `EventPublisher` (`publish_many`) y `Clock` (`now`) | `KafkaEventPublisher` (aiokafka, `acks=all`, idempotente) y *mapper* de dominio a `telemetry-point.v1` | Router FastAPI, dependencia de autenticación que produce `DeviceIdentity`, middleware de límite de cuerpo, esquemas Pydantic con `extra="forbid"`, manejador de errores `problem+json`, middleware de `request_id` y cabeceras |
| `processor` | Value objects (`VehicleId`, `EventTime`, `ReceivedTime`, `GeoPoint`) y entidad `TelemetryPoint` | `ProcessTelemetryBatch` (en este change solo persiste); puerto `TelemetryHistory` (`append_many`) | `PostgresTelemetryHistory` (asyncpg) | Consumidor Kafka (bucle `getmany`) y `/health` |

- **Puertos:** se definen en `application/ports.py` con `Protocol`, con 3 métodos como máximo.
- **`bootstrap.py`:** cada módulo construye los adaptadores y los casos de uso dentro de un `lifespan` o `async with`, y cierra los recursos al apagar (DI1–DI10).
- **Errores:** se modelan como errores de dominio tipados que `interfaces` traduce a códigos HTTP. Los casos de uso no conocen códigos HTTP.

### 2. Validación: dónde vive cada regla
- **Pydantic en `interfaces`:** valida la estructura, los tipos y los campos extra, y produce `422`.
- **Política de dominio:** valida rangos, fecha futura y ventana offline con el reloj inyectado, y produce rechazos por punto con su motivo.
- **Por qué no todo en Pydantic:** la regla de tiempo depende de "ahora" y del dominio. Si viviera en Pydantic se acoplaría al framework y no se podría probar con un reloj falso.
- **Prueba de contrato:** los modelos Pydantic se comparan con los JSON Schema y los ejemplos válidos e inválidos de `contracts/`, para que no se desvíen.

### 3. Límite de cuerpo como middleware ASGI propio
- **Cómo funciona:** el middleware cuenta los bytes mientras lee el cuerpo. Con `Content-Encoding: gzip`, descomprime de forma incremental con `zlib.decompressobj` y corta al superar 1 MB descomprimido.
- **Por qué:** no se confía en `Content-Length`. Así se mitigan las bombas gzip sin cargar el cuerpo completo en memoria.
- **Alternativa descartada:** el límite del servidor ASGI, que no ve el tamaño descomprimido.

### 4. Publicación con `acks=all` antes de responder
- **Orden:** el `202` se envía después de que el broker confirma todos los aceptados.
- **Timeout:** la publicación tiene un timeout explícito (`KAFKA_PUBLISH_TIMEOUT_S`, 5 s). Si vence, se responde `503` con `Retry-After`.
- **Productor:** usa `enable_idempotence=True` y la compresión configurada.
- **Alternativa descartada:** responder antes de confirmar, que pierde datos si el broker cae.

### 5. Persistencia por lotes con `unnest` y `ON CONFLICT DO NOTHING`
- **Cómo:** un solo `INSERT … SELECT FROM unnest($1::uuid[], $2::timestamptz[], …) ON CONFLICT (vehicle_id, recorded_at) DO NOTHING` por lote. La geografía se construye con `ST_SetSRID(ST_MakePoint(lon, lat), 4326)::geography`.
- **Por qué:** es parametrizado (D1), es una única ida y vuelta a la base de datos y es idempotente.
- **`ON CONFLICT DO NOTHING` sin columnas (desviación del texto anterior):** nombrar `(vehicle_id, recorded_at)` exigiría `SELECT` sobre la tabla, y el rol `processor_rw` solo tiene `INSERT` (mínimo privilegio, D2). La tabla tiene un único índice único, el de la clave primaria, así que el efecto es el mismo. Lo vigila una prueba en `test_migrations.py`: si alguien añade otro índice único, falla.
- **Alternativa descartada:** `COPY`, que no admite `ON CONFLICT`.

### 6. Commit de offsets y mensajes que no cumplen el contrato
- **Commit:** el consumidor usa `enable_auto_commit=False` y lee con `getmany(max_records=500, timeout_ms=200)`. Al terminar `append_many`, confirma los offsets de las particiones procesadas.
- **Mensaje que no cumple el contrato:**
  - Se pausa **solo esa partición** con `consumer.pause()` y no se confirma su offset. Se registra un error con la partición, el offset y el motivo, sin el contenido.
  - El resto de las particiones sigue avanzando.
  - Una partición pausada es visible: `GET /health` responde `503 {"status": "degraded", "paused_partitions": [...]}` mientras haya alguna, y se registra un `error` (`partitions_still_paused`) cada `CONSUMER_PAUSED_REMINDER_S` (60 s). Si nadie la revisa en 7 días, la retención de Kafka borra los mensajes válidos que quedaron detrás.
  - El change 2 reemplaza este comportamiento por la DLQ (RF-11).
- **Errores de la base de datos:** se clasifican por SQLSTATE en el adaptador.
  - **Reintentables** (clases 08, 40, 53 y 57, y pérdida de conexión): `HistoryUnavailable`, se reintentan sin confirmar.
  - **De datos persistentes** (clases 22 y 23): `HistoryRejected`. No matan el proceso, porque reiniciar repetiría el mismo lote. Pausan las particiones del lote como un mensaje inválido y se registran con partición, primer offset y SQLSTATE, sin contenido.
  - **Cualquier otro** (por ejemplo clase 42, falta de permisos): propaga y el proceso falla, porque es un error de configuración o un fallo del código.
- **Base de datos caída:** se reintenta con `retry_with_backoff` (base de 1 s, **techo de espera de 30 s** entre intentos, jitter completo) sin confirmar. Kafka actúa como buffer.
  - **El "límite" es el techo de espera, no un número de intentos:** los reintentos no tienen tope mientras el proceso vive.
  - **Pertenencia al grupo:** durante la espera se pausan todas las particiones asignadas y se sigue llamando a `getmany` (devuelve vacío). Eso cuenta como sondeo, de modo que el grupo no expulsa al consumidor por `max_poll_interval_ms` ni reprocesa todo. Al recuperarse se reanudan solo las que se pausaron por la caída y siguen asignadas, no las pausadas por un mensaje inválido.
  - **Repausa en cada vuelta:** un rebalanceo crea estados de partición nuevos y sin pausar, y `getmany` leería esas particiones y avanzaría la posición (pérdida de datos al confirmar). Por eso, antes de cada `getmany` de la espera se vuelve a pausar toda partición asignada que no lo esté.
  - **`seek` defensivo:** si `getmany` devuelve registros de todos modos, se hace `seek` de cada partición al offset del primer registro devuelto, para que no se pierdan.
  - **Recorte tras un rebalanceo:** en cada vuelta se recortan al `assignment()` el conjunto de particiones pausadas para siempre y el de las pausadas por la caída. Así `/health` no queda en `degraded` por una partición que ya no es nuestra; si vuelve a asignarse, se lee desde el offset confirmado y se pausa otra vez.
  - **Estado visible:** cada espera deja un `warning` (`history_unavailable_retrying`), y las particiones pausadas para siempre aparecen en `/health`.
  - **Tiempos del grupo** (cálculo en `config.py`, AUD-001): `max_poll_interval_ms` 60 s (3 veces el peor intento, de 20 s), `session_timeout_ms` 30 s y `request_timeout_ms` 40 s.
- **Commit fallido:** un `KafkaError` al confirmar se registra y el bucle sigue. El siguiente lote confirma un offset posterior que cubre el anterior, y si el proceso muere antes, el lote se relee y es seguro por idempotencia.
- **Arranque:** `create_pool` y `kafka.start()` se reintentan con `retry_with_backoff` hasta `STARTUP_TIMEOUT_S` (60 s); luego el proceso termina con `startup_dependency_unavailable` y Compose decide.
- **`SIGTERM`:** se termina el lote en curso, se confirma y se cierra.
- **Alternativa descartada:** terminar el proceso ante un mensaje que no cumple el contrato. Compose lo reiniciaría y volvería a caer en el mismo mensaje, en bucle.

### 7. Migraciones, roles y semillas
- **Alembic en `infra/db/migrations/`:**
  - Usa SQLAlchemy con el driver `psycopg` síncrono, solo para migrar.
  - Cada revisión ejecuta SQL explícito con `op.execute`.
  - La revisión inicial crea:
    - las extensiones `timescaledb` y `postgis`;
    - los esquemas `telemetry` y `fleet`;
    - `fleet.vehicles` y `fleet.devices`;
    - la hypertable con las políticas de compresión (7 días) y retención (90 días);
    - los roles `processor_rw` y `verify_ro` como `NOLOGIN`, con sus permisos y su `statement_timeout`.
  - Las demás tablas llegan en sus changes.
- **Contraseñas fuera de las migraciones:** tras `alembic upgrade head`, el contenedor `db-migrate` ejecuta `infra/db/bootstrap_roles.py`. El script habilita `LOGIN` y asigna las contraseñas que lee de los secretos montados, con `psycopg.sql.Literal`. Ninguna contraseña queda en el código ni en el historial.
- **Semillas idempotentes** (`infra/db/seeds/`):
  - `SEED_VEHICLES` vehículos (500 por defecto), cada uno con un dispositivo.
  - Identificadores deterministas (`uuid5` sobre un *namespace* fijo) y placas sintéticas.
  - Se cargan con `ON CONFLICT DO NOTHING`.
- **Imagen de migración separada:** el Dockerfile tiene un *target* `migrator`, que incluye el grupo `migrate` e `infra/db/`, y un *target* `service` sin Alembic. Así la imagen de los servicios no lleva herramientas de migración.

### 8. Aprovisionamiento fuera del paquete `fleet`
- **Dónde:** `services/backend/scripts/provision_devices.py`, ejecutado en el anfitrión con `uv run` (`make device-token` y `make load-tokens`).
- **Clave privada:** lee la clave privada de dispositivos de `secrets/`.
- **Comprobación del dispositivo:** consulta en la base de datos (rol `verify_ro`, `127.0.0.1:5432`) que el dispositivo existe y pertenece al vehículo.
- **Tokens del simulador:** el modo masivo escribe `secrets/k6-device-tokens.json`, que está ignorado por git.
- **Por qué fuera de `src/`:** el Dockerfile solo copia `src/`, así que el script y la clave privada nunca entran en la imagen de los servicios (ADR-017).
- **Alternativa descartada:** `fleet.shared.provisioning`, que dejaría el código de firma dentro de los cuatro servicios.

### 9. Compose
- **Servicios:** `kafka` (KRaft, 1 nodo, `auto.create.topics.enable=false`), `kafka-init`, `db` (`timescale/timescaledb-ha`, pg17), `db-migrate`, `ingestion` y `processor`, más `k6` en el perfil `load`.
- **Redes:** `backend` (interna) y `edge` (solo `ingestion`).
- **Puertos:** todos en `127.0.0.1`. `ingestion` publica `${INGESTION_BIND:-127.0.0.1}:8001→8000`.
- **Healthchecks:**
  - `kafka`: `kafka-broker-api-versions.sh`.
  - `db`: `pg_isready`.
  - Servicios propios: `python -c` con `urllib` contra `/health`, porque la imagen *slim* no trae `curl`.
- **Endurecimiento de los servicios propios:** usuario no root (UID fijo), `read_only: true` con `tmpfs: /tmp`, `cap_drop: [ALL]`, `no-new-privileges` y límites de memoria.
- **Secretos:** se montan por archivo y en solo lectura.
- **Kafka:** se configura con las variables `KAFKA_*`, incluidas `KAFKA_SECURITY_PROTOCOL=PLAINTEXT` y `KAFKA_SASL_MECHANISM` (vacía en local).

### 10. Simulador k6
- **Script:** `tools/load/fleet.js` con un usuario virtual por vehículo semilla. Cada uno avanza por una ruta en Bogotá y envía un lote cada `INTERVAL_S` con `POINTS_PER_BATCH` puntos.
- **Identificadores:** los `event_id` UUIDv7 se generan con una función propia en JavaScript, sin dependencias.
- **Tokens:** se leen de `secrets/k6-device-tokens.json`, montado en solo lectura en el contenedor `grafana/k6`.
- **Umbrales:** `http_req_duration{expected_response:true}` con p(95) < 300 y `http_req_failed` < 0.01.
- **Resultados:** `handleSummary` escribe `tools/load/results/summary.json` (ignorado por git) con los puntos aceptados.
- **Verificación:** la consulta de conteo está en `tools/load/README.md`.

### 11. Workflow `backend-ci`
- **Disparadores y permisos:** se ejecuta en `push` y `pull_request` con filtros `services/backend/**`, `contracts/**`, `openspec/**` y `Makefile`. Usa `permissions: contents: read`.
- **Acciones:** `actions/checkout`, `astral-sh/setup-uv` y `actions/setup-node` (Node 22.20 o superior), todas fijadas por SHA.
- **Pasos:**
  - Se instala la CLI de OpenSpec 2.3.0.
  - Se ejecuta `make check`.
  - En un *job* aparte, `make test-integration`: testcontainers usa el Docker del runner.

### 12. Dimensionamiento (regla AUD-001)
- **Lote de consumo de 500:** coincide con el tamaño de lote de la ingesta. Con 1.000 puntos/s de diseño son unas 2 iteraciones por segundo y por partición activa, muy por debajo del costo de un `INSERT` por lote. Las 12 particiones permiten hasta 12 procesadores (ADR-003).
- **Simulación por defecto:** 200 vehículos, 1 lote cada 10 s con 2 puntos, durante 5 min. Son unas 20 peticiones/s y 40 puntos/s, de modo que un portátil con 8 GB para Docker sostiene Kafka, TimescaleDB y los servicios con margen. La escala de diseño la cubre el change 5.
- **Pool de asyncpg del procesador:** de 2 a 4 conexiones. Hay un solo lote en curso por instancia, más el chequeo de salud.
- **Memoria:** Kafka con `-Xmx512m`; TimescaleDB con `shared_buffers=512MB` (25 % de su `mem_limit` de 2 GB; revisión R10), dentro de los 6–8 GB que pide `local-environment.md`.

## Risks / Trade-offs

- **[Riesgo] Un mensaje que no cumple el contrato bloquea su partición hasta el change 2** → Mitigación: solo lo publica `ingestion`, que ya valida, y la pausa afecta a una sola partición. Queda registrado con partición y offset, `/health` pasa a `503 degraded` y el error se repite cada 60 s.
- **[Riesgo] Base de datos caída durante mucho tiempo** → Mitigación: el consumidor sigue en el grupo con las particiones pausadas y reintenta cada 30 s como máximo, sin tope de intentos. Kafka retiene 7 días; pasado ese plazo se perdería lo no consumido. El límite real es esa retención, no el proceso.
- **[Riesgo] El aprovisionamiento depende de que la base de datos esté levantada** → Mitigación: es un paso posterior a `make up`, y el script muestra un error claro si no puede conectar.
- **[Riesgo] Una etiqueta de imagen fijada puede no existir o no combinar las versiones de PostgreSQL, TimescaleDB y PostGIS** → Mitigación: la primera tarea de infraestructura verifica las etiquetas en los registros y registra el resultado en `local-environment.md`.
- **[Compromiso] Dos drivers de PostgreSQL** (`asyncpg` en los servicios y `psycopg` en las migraciones) → aprobado. Cada uno queda aislado en su lugar.
- **[Compromiso] Dos lecturas en el mismo instante exacto se tratan como una** → consecuencia aceptada de la clave primaria (`data-model.md`).
- **[Riesgo] La CI de integración es lenta, porque levanta Kafka y TimescaleDB** → Mitigación: va en un *job* aparte y en paralelo con `make check`.

## Migration Plan

- **Despliegue:** es la primera versión. `make keys`, `make up` y después `make load-tokens` y `make load`.
- **Reversión:** `make down` detiene sin borrar datos. `make clean` borra los volúmenes, con confirmación. Las migraciones admiten `alembic downgrade base` en local.

## Open Questions

- Etiquetas exactas de las imágenes (`apache/kafka`, `timescale/timescaledb-ha` pg17, `python:3.13-slim`, `grafana/k6`). Se fijan al implementar, después de verificarlas; no cambian el diseño.
