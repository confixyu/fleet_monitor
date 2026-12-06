# Proposal

## Why

La prueba pide un **script de carga y caos que simule cientos de vehículos, con un 10 % de peticiones duplicadas y un 5 % de errores**. El simulador k6 actual (`tools/load/fleet.js`) ya mueve 200 vehículos por Bogotá, pero solo envía lotes válidos. Además, la verificación de pérdidas y duplicados es una consulta manual, y `make verify-load` falla a propósito.

Es el change 5 del orden de entrega (`docs/01-problem/requirements.md` §6). Implementa:
- **Requisitos:** RF-50, RF-51, RNF-03 (p95 de ingesta < 300 ms) y RNF-04 (sin pérdidas ni duplicados).
- **Controles:** B1 y B2 en el escenario de errores (token alterado o ausente → `401`; `vehicle_id` en el cuerpo → `422`).
- **Decisiones que aplica:** ADR-016 (un solo script k6 parametrizado) y ADR-017.

## What Changes

- **`tools/load/fleet.js`:** en cada iteración, cada vehículo decide qué envía.
  - **Lote válido (≈ 85 %):** como hoy.
  - **Duplicado (10 %, `DUPLICATE_SHARE`):** reenvía su último lote válido idéntico, con los mismos `event_id`, cuerpo e `Idempotency-Key`. Debe responder `202`.
  - **Error (5 %, `ERROR_SHARE`):** una petición inválida del catálogo, elegida al azar:
    - JSON roto;
    - latitud 91;
    - campo obligatorio ausente;
    - fecha futura;
    - 501 puntos;
    - `vehicle_id` en el cuerpo;
    - token con la firma alterada;
    - sin token.

    Cada caso tiene su código `4xx` esperado.
  - **Etiquetas y umbrales:** cada petición se etiqueta por tipo (`kind`), con un umbral por tipo:
    - válidas: < 1 % de fallos y p95 < 300 ms;
    - duplicados: 100 % `202`;
    - errores: 100 % con el `4xx` esperado;
    - **cero respuestas `5xx`**.
  - **Resumen:** `points_accepted` cuenta solo los puntos únicos (los duplicados no suman), con contadores por tipo.
- **`make verify-load`:** un script de Python solo con la biblioteca estándar (`tools/load/verify.py`) que lee `results/summary.json` y consulta la base de datos con el rol de solo lectura `verify_ro`. Falla si:
  - las filas de la corrida no coinciden con `points_accepted` (pérdida o duplicado);
  - alguna detención tiene más de una alerta;
  - k6 informó algún `5xx`.

  Muestra el resultado en una tabla corta.
- **`tools/load/README.md`:** las variables nuevas y cómo leer el resultado.

**Fuera de alcance**, recortado a lo que pide la prueba:
- El caos de contenedores (`tools/chaos`, RF-54 en Could) y `verify-load` como servicio de Compose.
- El conteo de la DLQ.
- El token vencido o firmado con otra clave: k6 no firma EdDSA sin dependencias. Basta el token alterado, que prueba el mismo rechazo de firma.

**Riesgos y casos borde:**
- **Duplicados casi simultáneos con el original:** el procesador los neutraliza con `ON CONFLICT DO NOTHING` (ADR-016).
- **Errores de la carga contra el límite de tasa:** son pocos y van repartidos, así que no deberían agotar el cupo.
- **Lag del procesador:** `verify-load` espera a que el lag llegue a 0 o lo informa, sin dar un falso negativo.

**Revisores:** `streaming-resilience-reviewer` (k6 y verificación) y `security-reviewer` (casos de abuso y manejo del secreto `verify_ro`). `architecture-guardian` siempre.

**Dependencias nuevas:** ninguna. Se usan k6 1.8.3, que ya está fijado, y la biblioteca estándar de Python.

## Capabilities

### New Capabilities

(ninguna)

### Modified Capabilities

- `fleet-simulation`: duplicados y errores configurables, umbrales por tipo y verificación automática posterior.

## Impact

- **Código:** `tools/load/fleet.js`, `tools/load/verify.py` (nuevo) y `tools/load/README.md`.
- **Herramientas:** `Makefile` (`verify-load`) y el servicio `k6` en `infra/docker-compose.yml` (`DUPLICATE_SHARE` y `ERROR_SHARE`).
- **Backend, base de datos y contratos:** sin cambios.
