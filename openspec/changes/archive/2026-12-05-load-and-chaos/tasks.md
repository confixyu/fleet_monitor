# Tasks

> La prueba de este change es la propia corrida: cada tarea se verifica ejecutándola. Ninguna tarea supera las 300 líneas de cambio.

## 1. Simulador

- [x] 1.1 `fleet.js`: decisión por iteración, duplicado del último lote válido, catálogo de errores con su código esperado, etiquetas `kind` y `case`, `responseCallback` por tipo, umbrales por tipo, contador `server_errors` y `points_accepted` solo de lotes válidos. Validación de `DUPLICATE_SHARE` y `ERROR_SHARE` en `setup()`. En `infra/docker-compose.yml`, las variables del servicio `k6`. Verificar con una corrida corta (`make load VUS=20 DURATION=1m INTERVAL_S=5`): los tres tipos aparecen, los umbrales pasan y no hay `5xx`.

## 2. Verificación

- [x] 2.1 `tools/load/verify.py` (biblioteca estándar) y `make verify-load`: espera de lag, consulta con `verify_ro` sin exponer la contraseña, tabla de resultado y código de salida. Verificar después de la corrida de 1.1: termina con código 0. Además, comprobar que falla con un `summary.json` adulterado (`points_accepted` + 1, en una copia temporal).
- [x] 2.2 `tools/load/README.md`: variables nuevas, umbrales por tipo y uso de `verify-load`.

## 3. Verificación final

- [x] 3.1 Corrida por defecto (`make load`, 200 vehículos, 5 min) y `make verify-load`, registradas en `verification.md`: peticiones por tipo, p95, `5xx` = 0, filas = puntos aceptados y 0 detenciones con más de una alerta. `openspec validate load-and-chaos --strict`.

## Workflow follow-up

- `/review` en una sola ronda: `streaming-resilience-reviewer` y `security-reviewer` (Sonnet) y `architecture-guardian` (Opus). Se corrigen los hallazgos bloqueantes y mayores; los menores quedan como deuda.
- `/openspec-archive-change` y un solo commit.
