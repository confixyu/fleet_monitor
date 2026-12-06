# Design

## Context

La motivación está en `proposal.md` y el comportamiento en `specs/`. ADR-016 ya decidió un solo script k6 parametrizado, con la idempotencia resuelta en el procesador.

**Estado actual:**
- `fleet.js` envía solo lotes válidos y cuenta `points_accepted` desde las respuestas `202`.
- El README documenta una consulta SQL manual con el rol `verify_ro`.
- `make verify-load` falla a propósito.

**Criterio:** lo mínimo para cumplir RF-50 y RF-51.

## Goals / Non-Goals

**Goals:**
- 10 % de duplicados y 5 % de errores con un resultado esperado por tipo.
- Cero `5xx`.
- Una verificación automática y reproducible.

**Non-Goals:**
- Caos de contenedores, `verify-load` en Compose y conteo de la DLQ.

## Decisions

### 1. Decisión por iteración
- Cada iteración sortea un número `r`: `r < ERROR_SHARE` envía un error; si no, `r < ERROR_SHARE + DUPLICATE_SHARE` envía un duplicado del último lote válido; en otro caso envía un lote válido.
- La primera iteración de cada vehículo siempre es válida: aún no hay lote que duplicar.
- Un valor no válido en las fracciones (negativo o con suma > 1) hace fallar `setup()`.

### 2. Catálogo de errores
Una tabla de `{name, build(device) → {body, headers}, expected}`:
- JSON roto → 400;
- `lat: 91` → 422;
- sin `recorded_at` → 422;
- fecha futura → 422 (todos los puntos rechazados);
- 501 puntos → 422;
- `vehicle_id` en el cuerpo → 422;
- token con la firma alterada → 401;
- sin `Authorization` → 401.

Los códigos se confirman contra la ingesta en la primera corrida, y cualquier diferencia se ajusta a lo que dice `docs/05-data/api.md`. Cada petición lleva la etiqueta `kind:error` y `case:<name>`.

### 3. Métricas y umbrales
- `http.setResponseCallback` deja de aplicarse globalmente: cada petición pasa `responseCallback` según su tipo (`202` para válidas y duplicados, el `4xx` esperado para errores). Así `http_req_failed{kind:...}` mide lo que importa.
- **Umbrales:**
  - `http_req_failed{kind:valid}` < 1 %;
  - `http_req_failed{kind:duplicate}` == 0 y `http_req_failed{kind:error}` == 0;
  - `http_req_duration{kind:valid}` p95 < 300 ms;
  - contador `server_errors` (cualquier `5xx`) == 0.
- **Contadores:** `points_accepted` solo suma desde las respuestas de lotes válidos, más `requests_valid`, `requests_duplicate` y `requests_error`.

### 4. `verify.py`
- **Entrada:** lee `tools/load/results/summary.json` (`started_at`, `points_accepted`, `server_errors`).
- **Espera de lag:** `docker compose exec kafka kafka-consumer-groups.sh --describe --group processor`, hasta que el lag llegue a 0, con un tope de 120 s. Si no llega, falla indicando el lag.
- **Consulta:** con `psql` dentro del contenedor `db` y el rol `verify_ro`. La contraseña la lee el script desde `secrets/verify_ro_password` y la pasa por `PGPASSWORD` al proceso, nunca por la línea de comandos ni por logs. Comprueba:
  - las filas de `telemetry.telemetry_points` con `received_at >= started_at`;
  - las detenciones con más de una alerta.
- **Salida:** imprime una tabla (esperado frente a obtenido) y sale con código 1 si algo no cuadra.
- **Cálculo (AUD-001):** con 200 vehículos, un lote cada 10 s y 2 puntos son unos 40 puntos/s. Una corrida de 5 min da unos 12.000 puntos: la consulta por `received_at` sobre un *chunk* de 6 h tarda milisegundos.

## Risks / Trade-offs

- **[Riesgo] Puntos válidos rechazados por la ingesta por razones legítimas (fuera de la ventana).** → `points_accepted` cuenta solo los `accepted` de cada respuesta, así que la comparación sigue siendo exacta.
- **[Compromiso] Sin token vencido ni firmado con otra clave.** → El token alterado prueba el mismo rechazo de firma (B1).
- **[Riesgo] Otras cargas en paralelo (el móvil o el dashboard) añaden puntos en la ventana.** → El README indica no mezclar corridas; la verificación usa la ventana de la corrida.

## Migration Plan

Sin migraciones. `make load` y luego `make verify-load`.
