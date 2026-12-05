# Contratos

> **Fuente de verdad** de los mensajes que cruzan fronteras entre componentes (ADR-012). El backend, el dashboard, el móvil y k6 se prueban contra estos archivos.

| Archivo | Mensaje | Productor → consumidor |
|---|---|---|
| [`telemetry-batch.v1.schema.json`](telemetry-batch.v1.schema.json) | Lote HTTP de `POST /v1/telemetry/batches` | Móvil, k6 → `ingestion` |
| [`telemetry-point.v1.schema.json`](telemetry-point.v1.schema.json) | Tópico `telemetry.raw.v1` | `ingestion` → `processor` |
| [`vehicle-state-changed.v1.schema.json`](vehicle-state-changed.v1.schema.json) | Tópico `vehicle.state-changed.v1` | `processor` → `fleet-api` |
| [`alert.v1.schema.json`](alert.v1.schema.json) | Tópico `alerts.v1` | `processor` → `fleet-api` |
| [`asyncapi.yaml`](asyncapi.yaml) | Catálogo de tópicos, claves, operaciones y DLQ | — |
| [`examples/`](examples/) | Ejemplos válidos e inválidos (`invalid-*`) | Pruebas de contrato |

## Reglas

1. **JSON Schema draft-07**, por compatibilidad con Python, TypeScript, Dart, k6 y AsyncAPI.
2. `additionalProperties: false` en todos los objetos: un campo inesperado es un error, no se ignora (ADR-017: por eso un lote con `vehicle_id` se rechaza).
3. **Nunca se modifica un `vN` publicado** de forma incompatible: se crea `vN+1` (archivo y tópico nuevos) y se migra a los consumidores.
4. Cambios compatibles (agregar un campo opcional) sí se permiten en el mismo `vN`, con la revisión del subagente `streaming-resilience-reviewer`.
5. Los rangos (`lat`, `lon`, `speed_kmh`…) se validan aquí; las reglas que dependen del tiempo (fecha futura, ventana offline) se validan en `ingestion`.

## Cómo se verifica (pruebas de contrato)

- **Backend:** los modelos Pydantic de `interfaces` se validan contra estos esquemas, y cada ejemplo de `examples/` se acepta o rechaza según corresponda.
- **Móvil:** el serializador del lote produce JSON que valida contra `telemetry-batch.v1`.
- **k6:** el generador de lotes válidos se valida contra el esquema; los inválidos usan los casos `invalid-*`.
- **CI:** los esquemas y ejemplos se validan en cada cambio a `contracts/` (y `asyncapi.yaml` con el validador de AsyncAPI).
