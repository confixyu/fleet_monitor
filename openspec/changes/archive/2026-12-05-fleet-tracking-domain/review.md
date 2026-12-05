# Revisión del change `fleet-tracking-domain`

- **Fecha:** 2026-12-05.
- **Base:** cambios sin commitear sobre `a71b2e6`.
- **Revisores:** `architecture-guardian` (Opus, en modo de solo lectura), `streaming-resilience-reviewer` (Sonnet) y `security-reviewer` (Sonnet).

## Verificaciones

| Comando | Resultado |
|---|---|
| `make check` | Verde: 394 pruebas, `mypy --strict` sin errores (83 archivos), `import-linter` con 5 contratos cumplidos (117 archivos, 338 dependencias) y `spec-check` sin avisos |
| `make test-integration` | 87/87 |
| Escenarios manuales | Ver `verification.md`: detenidos en zona crítica, eventos en Kafka y paso a sin señal |

## Hallazgos mayores

| # | Origen | Archivo | Problema | Estado |
|---|---|---|---|---|
| M1 | arquitectura | `domain/tracking.py`, `use_cases/sweep_vehicle_states.py` | **El *sweeper* se salta I4:** un punto diferido deja `last_received_at` reciente y `alerted=False`. En el siguiente barrido, una detención pasada sincronizada tarde genera una alerta, en contra de la spec `fleet-alerts` "Sin alertas por datos pasados" | Resuelto |
| M2 | arquitectura | `domain/tracking.py`, `domain/alert_policy.py` | **OCP roto:** `evaluate_prolonged_stop` siempre crea el mismo evento, el chequeo de zona es propio de una política, `OpenStop.alerted` es un solo `bool` y `apply` recibe una sola política. Una alerta nueva obliga a cambiar código existente | Resuelto |
| M3 | arquitectura | `application/ports.py`, `postgres_vehicle_tracking_repository.py` (`find_sweep_candidates`) | La SQL de candidatos repite la regla de la política, y `alert_after` se filtró al `Protocol` | Resuelto |
| M4 | arquitectura | `use_cases/sweep_vehicle_states.py` | `EventTime(now)` en el caso de uso (confusión de I6). La regla "silencioso no alerta" depende del orden de las llamadas en el caso de uso | Resuelto |
| M5 | arquitectura | `domain/tracking.py`, repositorio | El agregado es mutable y público, y se rehidrata sin validar invariantes (`STOPPED` sin `open_stop`, candidata y detención a la vez…) | Resuelto |
| M6 | arquitectura, resiliencia | `bootstrap.py`, `sweep_loop.py`, `outbox_relay.py`, repositorio `_load` | **Fila venenosa → bucle de reinicios:** un error no clasificado (por ejemplo, una placa que no cumple `Plate`, o `HistoryRejected` en el *relay*) mata la tarea, apaga el proceso entero (ingesta incluida) y vuelve a fallar al reiniciar | Resuelto |
| M7 | arquitectura (pruebas) | `tests/unit/processor/test_process_telemetry_batch.py`, `domain/test_vehicle_tracking.py` | La mutación "no ordenar por `recorded_at`" sobrevive a las pruebas | Resuelto |
| M8 | resiliencia | `outbox_relay.py` (`_PURGE`) | La purga es un único `DELETE` sin límite. Tras una caída de Kafka supera el *timeout*, falla siempre y el outbox crece sin límite | Resuelto |
| M9 | resiliencia | `postgres_errors.py`, repositorio | Un 23505 o 23503 en la transacción del estado (dos consumidores con un vehículo nuevo durante un rebalanceo; una zona resembrada) pausa la partición de forma permanente, aunque reintentar funcionaría | Resuelto |
| M10 | resiliencia | `outbox_relay.py` | Una fila que Kafka rechaza siempre (tamaño, tópico) bloquea toda la cola del outbox sin cuarentena | Resuelto |
| M11 | resiliencia | `outbox_relay.py` | Un reintento tras un fallo parcial del lote puede publicar eventos de un vehículo fuera de orden | Resuelto |

## Hallazgos menores

| # | Origen | Problema | Estado |
|---|---|---|---|
| m1 | arquitectura | Faltan pruebas en los límites exactos de la histéresis (5,0 frente a 4,99 km/h; 50 m; 3 km/h; 30 m) | Resuelto |
| m2 | arquitectura | El *fake* de candidatos repite la regla; debería devolver un superconjunto | Resuelto |
| m3 | arquitectura | La prueba de "zona en el evento" no comprueba la zona | Resuelto |
| m4 | arquitectura | `HistoryUnavailable` y `HistoryRejected` se usan también para el estado, el outbox y las zonas: renombrarlos a `StoreUnavailable` / `StoreRejected` y mover los errores de los puertos a `application` | Resuelto |
| m5 | arquitectura | La UoW instancia repositorios fuera de `bootstrap` (DI3): inyectar fábricas o documentar la excepción | Resuelto |
| m6 | arquitectura | `TrackingConfig.offline_after` no lo usa `apply`; `mark_offline` lo recibe aparte | Resuelto |
| m7 | arquitectura | `save_many(trackings, events)`: el repositorio interpreta eventos. Alternativa: `tracking.pull_events()` | Deuda aprobada |
| m8 | arquitectura | `locate_many` corre dentro de la transacción con bloqueos; puede ir antes. Emparejar por índice en lugar de `id(point)` | Resuelto |
| m9 | arquitectura | `if tracking is None: continue` y `late = tracked - updates` en el caso de uso: `apply` debería devolver el resultado con la clasificación | Resuelto |
| m10 | arquitectura | `event_counts.py` no es un caso de uso; `is_status_change` pertenece a `VehicleStateChanged` | Resuelto |
| m11 | arquitectura | El bucle del *relay* está en `infrastructure` y el del *sweeper* en `interfaces/scheduler`. Falta justificar por escrito los reintentos ilimitados del *relay* | Resuelto |
| m12 | arquitectura | `event_id` sin tipo propio (`StateEventId`); `Clock.now()` devuelve un primitivo | Resuelto |
| m13 | arquitectura | `domain-design.md` y el glosario desactualizados (`VehicleStateChanged`, `DomainEventOutbox`, candidata, diferido, barrido, outbox, "tardío" con ≤) | Resuelto |
| m14 | resiliencia | El *upsert* con guarda descarta en silencio y aun así escribe `stops`, `alerts` y el outbox. Comprobar el número de filas afectadas | Resuelto |
| m15 | resiliencia | Candidatos del *sweeper* sin `LIMIT` y reescritura de agregados sin cambios | Resuelto |
| m16 | resiliencia | Falta índice en `fleet.alerts (stop_id)` | Resuelto |
| m17 | resiliencia | El apagado no tiene tope de tiempo (`producer.stop()`, `pool.close()`) ni un último intento de publicar | Resuelto |
| m18 | resiliencia | `STOP_ALERT_MINUTES` para la demo no está documentado en `.env.example` | Resuelto |
| m19 | resiliencia | El diseño dice que el *relay* se activa tras cada lote; el código solo hace sondeo | Resuelto |
| m20 | resiliencia, seguridad | DLQ: un *tombstone* se envía como `b""`, y `MessageSizeTooLarge` se reintenta sin límite | Resuelto |
| m21 | seguridad | `processor_rw` con `UPDATE` en `alerts` (no lo usa) y `UPDATE` completo en `outbox` (basta `published_at`) | Resuelto |
| m22 | seguridad | El motivo de rechazo incluye el nombre de campos extra controlados por el productor (log y cabecera de la DLQ) | Resuelto |
| m23 | seguridad | El mensaje de la alerta no filtra caracteres de control (importará al agente y al dashboard) | Resuelto |
| m24 | seguridad | La DLQ guarda datos personales durante 14 días: documentarlo en SECURITY.md | Resuelto |
| m25 | seguridad | La liberación del bloqueo del *relay* depende del reseteo del *pool*: documentar o probar | Resuelto |

## Correcciones y re-revisión

- **Primera ronda:** dos `implementer` (Sonnet) en paralelo, con propiedad de archivos separada.
  - **X:** dominio, aplicación y repositorio. Resolvió M1–M5, M7, la parte de M6 que toca el repositorio y la causa de M9.
  - **Y:** *relay*, consumidor, arranque y migración `0003`. Resolvió M6, M8–M11 y los menores de infraestructura y seguridad.
- **Decisiones del usuario:**
  - **M1:** criterio derivado `is_live(last_received_at, last_seen_at)`, sin columna nueva.
  - **Retención del outbox:** 6 h, con el cálculo escrito.
  - **`/health`:** `degraded` tras `WORKER_FAILURE_THRESHOLD` (10) fallos seguidos de un *worker*.
- **Re-revisión acotada:**
  - `architecture-guardian` (Opus, solo lectura): M1–M7 resueltos y 9 menores nuevos.
  - `streaming-resilience-reviewer` (Sonnet): M6, M9–M11 resueltos. M8 quedó parcial (purga sin índice) y abrió una media nueva (cuarentena frente al orden), más dos menores de apagado.
- **Ronda final:** resolvió todo lo pendiente.
  - **Migración `0004`:** índices `outbox_published_idx` y `outbox_quarantined_idx`. La purga filtra por `published_at`, verificado con `EXPLAIN`.
  - **Tópicos y cuarentena:** `InvalidTopicError` pasa a ser fallo de ciclo y los tópicos se validan al arrancar. `/health` muestra `quarantined_outbox_rows`, y los escenarios "Evento en cuarentena" y "Tópico inexistente" quedan en la spec `fleet-events`.
  - **Apagado:** el último intento de publicar va después del consumidor, con un plazo único de 45 s y `stop_grace_period` de 50 s (peor caso de 43 s calculado).
  - **Limpieza de código:**
    - `_evaluate_alerts` es privado.
    - La guarda del *upsert* lanza `StoreRejected(STATE_NOT_WRITTEN)`.
    - Se borraron los alias `History*`.
    - Se corrigieron las pruebas y la documentación.

## Abiertos tras la re-revisión

| # | Severidad | Problema | Estado |
|---|---|---|---|
| R1 | Media | La purga recorre la PK sin índice sobre `published_at` (M8 parcial) | Resuelto (`0004`) |
| R2 | Media | Cuarentena: hueco en el flujo por vehículo; `InvalidTopicError` mandaba todo a cuarentena sin señal | Resuelto (fallo de ciclo, validación al arrancar, `/health` y escenarios en la spec) |
| R3 | Menor | El último intento de publicar ocurría antes de que terminara el consumidor | Resuelto |
| R4 | Menor | El peor caso del apagado superaba `stop_grace_period` | Resuelto (plazo único de 45 s; 50 s de gracia) |
| R5–R13 | Menor | `evaluate_alerts` público; dos errores para "estado inválido"; alias `History*`; precisión de las pruebas; redacción de la documentación; restos en `flows.md`, `tasks.md`, `design-doc.md` y `proposal.md` | Resueltos |
| D7 | Deuda | Un vehículo con estado inválido ocupa una plaza del *sweeper* en cada ciclo (log de error cada 30 s) | Documentado en `design.md` (*Risks*) |
| D8 | Deuda | m7: `save_many(trackings, events)` frente a `tracking.pull_events()` | Diferido |

**Verificaciones finales:**
- `make check`: 513 pruebas, `mypy --strict` sin errores (87 archivos), `import-linter` con 5 contratos cumplidos y `spec-check` sin avisos.
- `make test-integration`: 117/117.
- `openspec validate fleet-tracking-domain --strict`: válido.

**Defectos de IA registrados en el audit log:** AUD-013 (invariante protegida en un camino del agregado y olvidada en otro).

## Veredicto

**Sin hallazgos bloqueantes ni mayores abiertos.** Queda la deuda D7–D8.

**Antes de archivar:** primero se archiva `walking-skeleton` (pendiente de su tarea 9.1, la CI en GitHub), porque los deltas `MODIFIED` de este change dependen de sus specs.
