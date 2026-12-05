# ADR-012: Contratos de mensajes con JSON Schema versionado (+ AsyncAPI)

- **Estado:** Aceptado
- **Fecha:** 2026-12-05
- **Relacionado con:** ADR-001 (monorepo), ADR-003 (Kafka), ADR-011 (ingesta)

## Contexto

Cuatro lenguajes o herramientas producen o consumen los mismos mensajes: Python (backend), TypeScript (dashboard), Dart (móvil) y JavaScript (k6). Si cada uno define su propio formato, aparece deriva silenciosa. Además, el móvil se desarrolla en paralelo con el backend: el contrato debe estar **congelado antes** de empezar.

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| **JSON Schema en `contracts/` + AsyncAPI** | Legible, validable en los cuatro lenguajes, sin infraestructura adicional | No hay validación centralizada en el broker |
| Avro / Protobuf + Schema Registry | Validación en el broker, compatibilidad gestionada | Otro componente; más complejidad en Dart y k6 para un MVP |
| Modelos definidos en cada componente | Rápido al inicio | Deriva garantizada |

## Decisión

- **Fuente de verdad:** [`contracts/`](../../contracts/README.md), en la raíz del monorepo.
  - `telemetry-batch.v1.schema.json`: lote HTTP del dispositivo.
  - `telemetry-point.v1.schema.json`: mensaje de `telemetry.raw.v1`.
  - `vehicle-state-changed.v1.schema.json`, `alert.v1.schema.json`: eventos de salida.
  - `asyncapi.yaml`: catálogo de tópicos, claves y mensajes.
- **Versionado:** un cambio incompatible crea `v2` (archivo y tópico nuevos); los cambios compatibles solo agregan campos opcionales.
- **Verificación (pruebas de contrato):** el backend valida sus modelos Pydantic contra los esquemas; el móvil y k6 validan sus ejemplos contra los mismos archivos; el dashboard genera sus tipos desde OpenAPI (que a su vez se prueba contra los esquemas).

## Consecuencias

- ✅ El móvil y el backend pueden avanzar en paralelo con un contrato congelado.
- ✅ Un cambio incompatible rompe las pruebas de contrato en CI.
- ↩️ Schema Registry con Avro queda como evolución si el número de productores y consumidores crece.
