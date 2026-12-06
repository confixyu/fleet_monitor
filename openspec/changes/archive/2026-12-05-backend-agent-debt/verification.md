# Verificación

## Pruebas (AUD-011: vistas fallar por aserción antes de implementar)

- `test_tool_calls_beyond_the_limit_per_step_get_an_error_and_are_not_run`: el 5.º y el 6.º resultado salían `success` en lugar de `error`.
- `test_tool_bridge.py` (truncado a 80 caracteres): fallaron por aserción (el nombre salía completo).
- `test_an_llm_timeout_not_below_the_deadline_fails_to_load`: `DID NOT RAISE ConfigurationError`.
- `make check`: verde (792 pruebas; `openspec validate --all --strict` 19/19; `openspec doctor` sin avisos).

## Compose (tarea 2.1)

Recreados `fleet-api`, `agent` y `dashboard` con `up -d --wait`: todos `healthy`.

- `curl /v1/vehicles` vía nginx sin cookie: `401`.
- `curl -X POST /v1/chat` con `Origin: http://localhost:8080`: `401`.
- `/health` del agente: `{"status":"ok","components":{"llm":"ok","fleet_api":"ok"}}`.
- Redes: `fleet-api` en `app` y `backend` (ya no en `edge`); `ingestion` en `backend` y `edge`.
- Primer intento: desde `ingestion`, `socket.create_connection(('fleet-api', 8000), 3)` **conectaba**, porque `ingestion` y `fleet-api` compartían `backend` (error del diseño, que solo movía `fleet-api` fuera de `edge`).
- Corrección: red interna `ingest` solo para `ingestion` y `kafka`; `ingestion` sale de `backend` (no usa la base de datos).
- Tras `make up` con las redes nuevas: todos los servicios `healthy`.
  - Desde `ingestion` a `fleet-api:8000`: `Name or service not known` (no resuelve).
  - Desde `ingestion` a `db:5432`: `Name or service not known`.
  - `/health` del agente: `{"llm": "ok", "fleet_api": "ok"}`; `/v1/vehicles` vía nginx sin cookie: `401`.
- De punta a punta: `make load VUS=10 DURATION=30s INTERVAL_S=5` (56 válidas, 3 duplicadas y 1 con error, 0 `5xx`, p95 12,3 ms) y `make verify-load`: 112 filas = 112 aceptados, lag 0, sin alertas repetidas.
