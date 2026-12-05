# ADR-014: Observabilidad con logs estructurados, métricas Prometheus y trazas OpenTelemetry

- **Estado:** Aceptado
- **Fecha:** 2026-12-05
- **Relacionado con:** [observability.md](../09-operations/observability.md)

## Contexto

Para demostrar escala y resiliencia hay que **medir**: lag de Kafka, latencia de punta a punta, estado de los breakers. La observabilidad se construye de forma incremental: lo mínimo útil primero.

## Decisión

| Nivel | Qué | Prioridad |
|---|---|---|
| 1 | **Logs JSON estructurados** con `service`, `request_id`/`trace_id`, `vehicle_id`, `event_id`; sin secretos ni coordenadas | Must |
| 1 | `/health` en cada servicio (usado por los healthchecks de Compose y del ALB) | Must |
| 1 | Propagación de `traceparent` en cabeceras HTTP y en headers de Kafka | Must (es solo pasar un valor) |
| 2 | `/metrics` en formato Prometheus con las métricas clave de [observability.md](../09-operations/observability.md) | Should |
| 3 | Prometheus + Grafana con un perfil de Compose (`--profile observability`) y un dashboard | Could |
| 3 | Exportación de trazas OpenTelemetry a un colector | Could |

Todo con estándares abiertos (OpenTelemetry, Prometheus): en la nube se usan los servicios administrados equivalentes sin cambiar el código.

## Consecuencias

- ✅ Desde el primer bloque se puede seguir un punto de punta a punta por su `event_id` y su `trace_id`.
- ✅ Las métricas que justifican RNF-01 y RNF-02 (lag, latencia) quedan definidas aunque Grafana sea Could.
- ⚠️ Sin el nivel 3, el análisis se hace con logs y con el resumen de k6.
