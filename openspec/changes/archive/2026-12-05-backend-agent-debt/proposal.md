# Proposal

## Why

Las revisiones de `operator-dashboard` y `operational-agent` dejaron deuda menor de seguridad y robustez que el usuario pidió adelantar:
- **Red compartida:** `fleet-api` comparte la red `edge` con `ingestion` y `k6`. Un servicio comprometido en esa red podría llamar a `fleet-api` directamente y forjar `X-Forwarded-For` para saltarse el límite de login (D1 de `operator-dashboard`).
- **Datos sin acotar hacia el LLM:** los nombres de zona y las placas llegan sin límite de longitud, así que un nombre enorme infla los tokens (D2 de `operational-agent`).
- **Herramientas por paso:** un solo paso del modelo puede pedir muchas herramientas en serie, y solo las acota el plazo de 30 s (D1).
- **Configuración incoherente:** `llm_timeout_s` debe ser menor que `agent_deadline_s` para que un LLM colgado se corte antes del plazo total, y hoy no se valida (D5).

## What Changes

- **Compose:** nueva red interna `app`, solo para `dashboard`, `fleet-api` y `agent`.
  - `fleet-api` sale de `edge`.
  - `agent` queda en `app` (para llegar a `fleet-api`) y en `edge` (para salir a internet hacia el LLM).
  - `dashboard` queda en `edge` (puerto publicado) y en `app`.
  - `ingestion` y `k6` ya no alcanzan `fleet-api`.
- **Agente:**
  - los nombres de zona y las placas se truncan a 80 caracteres antes de ir al LLM;
  - cada paso del modelo admite como máximo 4 llamadas a herramientas, y las que sobran reciben un error de "demasiadas herramientas" sin ejecutarse;
  - `AgentSettings` rechaza al arrancar `llm_timeout_s >= agent_deadline_s`.

**Fuera de alcance:** el resto de la deuda de los `review.md`.

**Dependencias nuevas:** ninguna.

## Capabilities

### New Capabilities

(ninguna)

### Modified Capabilities

- `operational-agent`: límites de herramientas por paso y de longitud de los datos, y configuración coherente.
- `local-environment`: red propia para la API de operadores.

## Impact

`infra/docker-compose.yml` y `services/backend/src/fleet/agent/**` (`tool_bridge`, `graph`, `config`), con sus pruebas. Sin migraciones ni cambios de contrato.
