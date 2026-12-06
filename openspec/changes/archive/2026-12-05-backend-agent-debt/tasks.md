# Tasks

> Prueba primero y vista fallar por aserción (AUD-011).

## 1. Agente

- [x] 1.1 Límite de 4 herramientas por paso, con pruebas en `test_langgraph_runtime.py` (6 pedidas → 4 ejecutadas y 2 errores, sin llamadas extra al puerto).
- [x] 1.2 Truncado a 80 caracteres en `tool_bridge`, con su prueba.
- [x] 1.3 Validación de `llm_timeout_s < agent_deadline_s` en `AgentSettings`, con su prueba. Verificar con `make check`.

## 2. Compose

- [x] 2.1 Red `app` (interna) y `fleet-api` fuera de `edge`. Verificar:
  - `make up` con todo `healthy`;
  - desde `ingestion`, la conexión a `fleet-api:8000` falla;
  - `curl` sin cookie a `/v1/vehicles` y `/v1/chat` vía nginx → 401;
  - `/health` del agente con `fleet_api: ok`.

  Registrar los resultados en `verification.md`.

## Workflow follow-up

- `/review` en una sola ronda, archivar y un solo commit.
