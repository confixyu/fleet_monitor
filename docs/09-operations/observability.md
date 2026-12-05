# Observabilidad

> Decisión en [ADR-014](../02-adr/ADR-014-observabilidad.md). Nivel 1 (logs, salud, propagación de trazas) es Must; métricas Should; Prometheus/Grafana Could.

## 1. Logs estructurados (Must)

Formato JSON, una línea por evento, a `stdout`.

| Campo | Siempre | Ejemplo |
|---|---|---|
| `ts` | Sí | `2026-12-05T15:04:10.410Z` |
| `level` | Sí | `info` |
| `service` | Sí | `processor` |
| `event` | Sí | `batch_processed` |
| `trace_id` / `request_id` | Si existe | `4bf92f35…` |
| `vehicle_id`, `event_id`, `batch_id` | Si aplica | — |
| `duration_ms`, `count` | Si aplica | — |

**Nunca en logs:** tokens, cookies, contraseñas, claves, coordenadas, cuerpos completos de peticiones, prompts o respuestas completas del LLM (SECURITY.md D5, A4).

Eventos mínimos: arranque y apagado; autenticación fallida (con motivo, sin el token); lote aceptado/rechazado (conteos); lote procesado (conteos, duración); mensaje a DLQ (motivo); transición de circuit breaker; alerta creada; error no controlado (con `request_id`).

## 2. Salud (Must)

`GET /health` en cada servicio: `200` si el proceso funciona. Usado por los healthchecks de Compose y por el ALB en la nube. No expone versiones ni datos internos.

## 3. Trazas (Must: propagación; Could: exportación)

`traceparent` (W3C) se acepta en HTTP, se genera si no llega, se copia a los headers de Kafka y a las llamadas `agent → fleet-api`. Así un punto se sigue de la ingesta al procesador por su `trace_id` aunque no haya colector.

## 4. Métricas (Should, formato Prometheus en `/metrics`)

| Métrica | Tipo | Servicio | Responde a |
|---|---|---|---|
| `ingestion_points_total{result=accepted\|rejected\|duplicate}` | counter | ingestion | Volumen y calidad |
| `ingestion_request_duration_seconds` | histogram | ingestion | RNF-03 |
| `ingestion_publish_failures_total` | counter | ingestion | Salud de Kafka |
| `processor_points_total{result=inserted\|duplicate\|late\|dlq}` | counter | processor | Idempotencia y datos tardíos |
| `processor_batch_duration_seconds` | histogram | processor | Capacidad |
| `processor_end_to_end_seconds` (`now − received_at`) | histogram | processor | **RNF-02** |
| `kafka_consumer_lag{group,partition}` | gauge | processor, fleet-api | **Escala** (criterio de salida de ADR-002) |
| `alerts_created_total{type}` | counter | processor | Negocio |
| `sse_clients` | gauge | fleet-api | Carga del tiempo real |
| `circuit_breaker_state{dependency}` (0 cerrado, 1 semiabierto, 2 abierto) | gauge | agent | Resiliencia |
| `agent_requests_total{outcome=ok\|degraded\|limited}` | counter | agent | Disponibilidad del chat |
| `agent_tokens_total{provider,model,direction}` | counter | agent | Costo (ADR-008) |

`/metrics` solo se publica en la red interna (nunca a través de nginx).

## 5. Dashboard de Grafana (Could)

Una sola pantalla: puntos/s aceptados, lag por partición, p95 de latencia de punta a punta, mensajes en la DLQ, estado de los breakers, alertas por minuto y tokens del agente.
