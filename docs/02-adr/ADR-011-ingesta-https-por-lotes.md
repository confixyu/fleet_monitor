# ADR-011: Ingesta por HTTPS en lotes

- **Estado:** Aceptado
- **Fecha:** 2026-12-05
- **Relacionado con:** ADR-003 (Kafka), ADR-010 (móvil), ADR-016 (k6), ADR-017 (seguridad)

## Contexto

Los dispositivos acumulan puntos mientras no tienen red y deben enviarlos "en bloque" al reconectar. La ingesta debe ser rápida, idempotente y fácil de probar con k6.

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| **HTTPS + lotes JSON (gzip)** | Encaja de forma natural con la sincronización en bloque; atraviesa cualquier red y proxy; fácil de probar con k6; autenticación estándar | Más overhead por mensaje que MQTT si se enviara punto a punto (mitigado con lotes) |
| MQTT | Ligero, pensado para IoT, sesiones persistentes | Otro broker que operar; autenticación y pruebas más complejas; no aporta ventaja con lotes |
| gRPC | Eficiente | Peor soporte en navegadores y proxies; más complejidad en Flutter y k6 |

## Decisión

`POST /v1/telemetry/batches` sobre HTTPS, con cuerpo JSON (opcionalmente gzip), de hasta 500 puntos.

- El contrato está en [`contracts/telemetry-batch.v1.schema.json`](../../contracts/telemetry-batch.v1.schema.json). **No contiene `vehicle_id`:** el vehículo sale del token (ADR-017).
- Respuesta `202` con aceptados y rechazados por `event_id` (aceptación parcial): un punto inválido no hace perder el lote.
- `Idempotency-Key` = `batch_id`, solo para trazabilidad; la idempotencia real la garantiza el procesador (ADR-016).
- Si Kafka no está disponible: `503` + `Retry-After`. La cola del móvil actúa como buffer.

## Consecuencias

- ✅ Un solo mecanismo para el móvil, k6 y cualquier cliente futuro.
- ✅ Ingesta sin acceso a base de datos: rápida y sin estado.
- ↩️ MQTT queda como evolución si aparecen dispositivos telemáticos dedicados.
