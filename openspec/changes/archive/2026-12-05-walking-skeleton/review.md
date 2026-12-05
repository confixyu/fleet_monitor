# Revisión del change `walking-skeleton`

- **Fecha:** 2026-12-05.
- **Base:** cambios sin commitear sobre `5522d18`.
- **Revisores:** `architecture-guardian` (Opus), `streaming-resilience-reviewer` (Sonnet) y `security-reviewer` (Sonnet).

## Verificaciones

| Comando | Resultado |
|---|---|
| `make check` | En verde: ruff, `mypy --strict` (64 archivos), `import-linter` (5 reglas cumplidas, 95 archivos, 189 dependencias), 190 pruebas y `spec-check` |
| `make test-integration` | 30 de 30 |
| `openspec validate walking-skeleton --strict` | Válido |
| SHA de las acciones de `backend-ci` | Coinciden con sus tags (verificado con `git ls-remote` y `gh api`) |

## Hallazgos

| # | Severidad | Origen | Archivo | Problema | Estado |
|---|---|---|---|---|---|
| R1 | Mayor | arquitectura, seguridad | `ingestion/interfaces/http/body_limit.py`, `router.py` | El middleware lee y descomprime hasta 1 MB **antes** de autenticar. Sin token se obtiene 413/415/400 en vez de 401 (desviación de la spec B1) y se consume CPU y memoria sin credenciales. No hay tiempo máximo de lectura. El comentario del router afirma lo contrario | Resuelto |
| R2 | Mayor | arquitectura, seguridad | `ingestion/interfaces/http/schemas.py` | Pydantic sin `strict=True`: acepta `"lat": "4.6"`, `"battery_pct": "50"` y `recorded_at` numérico, que el contrato rechaza (spec B3). Es incoherente con el procesador, que sí usa modo estricto | Resuelto |
| R3 | Mayor | seguridad | `infra/docker-compose.yml` (kafka) | El *listener* de depuración `127.0.0.1:29092` siempre está abierto: cualquier proceso local publica en `telemetry.raw.v1` sin token y con cualquier `vehicle_id` (se salta B1 y B2) | Resuelto |
| R4 | Mayor | resiliencia | `processor/interfaces/kafka/consumer.py`, `interfaces/http/health.py` | Una partición pausada por un mensaje inválido no se refleja en `/health` (sigue en 200). Si nadie la revisa en 7 días, la retención de Kafka borra los mensajes válidos que quedaron detrás | Resuelto |
| R5 | Mayor | resiliencia | `consumer.py`, `postgres_telemetry_history.py` | Solo `HistoryUnavailable` se reintenta. Otros errores recuperables de PostgreSQL (clases 40, 53, 57) matan el proceso y causan un bucle de reinicios con el mismo lote | Resuelto |
| R6 | Mayor | resiliencia | `consumer.py`, `processor/bootstrap.py` | El reintento a la base de datos no tiene límite y no se fijan `max_poll_interval_ms`, `session_timeout_ms` ni `request_timeout_ms`. Con la base de datos caída más de unos 5 min, el consumidor sale del grupo y todo se reprocesa | Resuelto |
| R7 | Menor | arquitectura, resiliencia | `ingestion/bootstrap.py`, `processor/bootstrap.py` | `producer.start()`, `create_pool` y `kafka.start()` no se reintentan al arrancar; depende de que Compose reinicie | Resuelto |
| R8 | Menor | resiliencia | `consumer.py` `_commit` | Solo se captura `CommitFailedError`; otros `KafkaError` al confirmar matan el proceso tras persistir | Resuelto |
| R9 | Menor | resiliencia | `ingestion/infrastructure/kafka_publisher.py` | Si vence el timeout, quedan futuros sin esperar. Un `503` no implica que el lote no se publicara (seguro por idempotencia, sin documentar) | Resuelto |
| R10 | Menor | resiliencia | `infra/docker-compose.yml` | Sin `stop_grace_period` en `db`, `kafka` y `processor`. `db` tiene 2 GB con `shared_buffers=1GB`: poco margen | Resuelto |
| R11 | Menor | arquitectura, resiliencia, seguridad | `Makefile`, `.env.example`, `docker-compose.yml` | `make verify-load` apunta a un servicio inexistente. `MAX_BATCH_POINTS` en `.env.example` no tiene efecto. El comentario del *keep-alive* afirma de más | Resuelto |
| R12 | Menor | seguridad | `shared/logging.py`, `interfaces/http/errors.py` | La traza de las excepciones y los logs de uvicorn no pasan por el filtro de claves sensibles (D5) | Resuelto |
| R13 | Menor | seguridad | `middleware.py`, `shared/tracing.py` | `re.match` con `$` acepta un `\n` final en `request_id` y `traceparent` | Resuelto |
| R14 | Menor | seguridad | `.dockerignore`, `Dockerfile`, `backend-ci.yml` | `*.pem` y `.env.*` no son recursivos; `uv` se instala con pip sin hash; `npm install` sin `--ignore-scripts` ni `timeout-minutes` | Resuelto |
| R15 | Menor | seguridad | `Makefile` `db-secrets`, `scripts/provision_devices.py` | `db_admin_password` con 644; `--output` acepta rutas fuera de `secrets/`; los tokens del simulador duran 30 días | Resuelto |
| R16 | Menor | arquitectura | `ingestion/domain/points.py`, `accept_telemetry_batch.py`, `schemas.py`, `dependencies.py` | `received_at` primitivo (falta `ReceivedTime`); el veredicto del lote vive en el caso de uso; el DTO conoce el comando; el verificador de token está tipado con la clase concreta y el accesor a `app.state` no tiene tipo | Resuelto |
| R17 | Menor | arquitectura | `postgres_telemetry_history.py` | `ON CONFLICT DO NOTHING` sin columnas (el rol solo tiene INSERT), desviado del diseño §5 y sin documentar | Resuelto |
| R18 | Menor | arquitectura | `tasks.md` 3.5, 5.3 y 5.4 | En esas tareas no se aplicó "prueba primero, que debe fallar" | Registrado (AUD-011) |
| D1 | Deuda | seguridad, resiliencia | Migración `0001` | Rol `provisioner_ro` con SELECT solo en `fleet.devices`, `idle_in_transaction_session_timeout` y `CONNECTION LIMIT`; la compresión a 7 días coincide con la retención de Kafka de 7 días. Requiere una revisión nueva de Alembic | Diferido |
| D2 | Deuda | seguridad | `Dockerfile`, Compose | Imágenes fijadas por tag, no por *digest* | Diferido |
| D3 | Deuda | seguridad | `shared/security.py` | La ingesta no consulta `revoked_at` (B10 es Should) | Diferido (documentar en SECURITY.md §5) |
| D4 | Deuda | resiliencia | `tools/load/` | La verificación de duplicados no prueba la idempotencia; reenviar un lote ya enviado lo haría | Diferido al change 5 |
| D5 | Deuda | arquitectura | `processor/domain/points.py` | `speed_kmh`, `heading_deg` y similares son primitivos en el core | Diferido al change 2 |
| D6 | Deuda | seguridad | `bootstrap_roles.py` | `ALTER ROLE … PASSWORD` en texto plano aparece en el log de PostgreSQL si la sentencia falla | Diferido |

## Re-revisión (correcciones de R1–R18)

- **Revisores:**
  - `security-reviewer` (Sonnet): R1–R3 y R11–R16 resueltos.
  - `streaming-resilience-reviewer` (Sonnet): R4, R5 y R7–R10 resueltos; R17 resuelto. R6 quedó parcial porque su corrección introdujo N1.
- **Verificaciones finales:**
  - `make check`: 283 pruebas, `mypy --strict` sin errores (66 archivos), `import-linter` con 5 contratos cumplidos y `spec-check` sin avisos.
  - `make test-integration`: 34/34.

| # | Severidad | Origen | Archivo | Problema | Estado |
|---|---|---|---|---|---|
| N1 | Mayor | resiliencia | `processor/interfaces/kafka/consumer.py` | La corrección de R6 pausaba una sola vez y descartaba lo que leía `getmany` durante una caída. Tras un rebalanceo, se perdían mensajes | Resuelto: se repausa en cada vuelta, `seek` defensivo y prueba de rebalanceo (unitaria e integración). Registrado como AUD-012 |
| N2 | Menor | resiliencia | `consumer.py` | Tras un rebalanceo, `/health` seguía en `degraded` por particiones que ya no tenía | Resuelto (recorte de las pausas a `assignment()`) |
| N3 | Menor | resiliencia | `infra/docker-compose.yml` | `unhealthy` por partición pausada, sin indicar que no debe reiniciar | Resuelto (comentario) |
| N4 | Menor | resiliencia | `consumer.py` `_rewind` | Si un segundo rebalanceo quita la partición entre `getmany` y `seek`, `IllegalStateError` reinicia el proceso (sin pérdida: el offset no se confirmó) | Abierto (deuda: saltar las particiones no asignadas y capturar `IllegalStateError`) |
| S1 | Baja | seguridad | `body_limit.py` | Sin token, una ruta desconocida da 401 en lugar de 404. Es preferible (no permite enumerar rutas), pero falta registrarlo en la spec B1 | Abierto (documentar) |
| S2 | Baja | seguridad | `docker-compose.yml` | El 503 de `--limit-concurrency` lo genera uvicorn y no lleva las cabeceras B6 | Abierto (documentar como excepción de B6) |
| S3 | Baja | seguridad | `body_limit.py` | El plazo de 408 cuenta desde el primer byte del cuerpo, no desde las cabeceras | Aceptado en el MVP |

## Veredicto

**Sin hallazgos bloqueantes ni mayores abiertos.** Quedan abiertos N4, S1 y S2 (menores o bajos) y la deuda D1–D6, anotados para changes posteriores. Defectos de IA registrados en el audit log: AUD-010, AUD-011 y AUD-012.

**Antes de archivar falta la tarea 9.1:** confirmar `backend-ci` en el primer push a GitHub.
