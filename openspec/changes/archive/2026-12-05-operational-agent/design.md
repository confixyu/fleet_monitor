# Design

## Context

La motivación está en `proposal.md` y el comportamiento en `specs/`. El diseño de fondo del agente está en `docs/08-agent/agent-design.md`; este documento fija lo que se implementa y lo que se recorta.

**Estado actual:**
- `fleet-api` sirve vehículos y alertas con sesión por cookie.
- `fleet.shared.security` verifica sesiones (`VerifiedSession`) y `fleet.shared.resilience` tiene backoff con jitter, pero no tiene circuit breaker.
- `services/backend/src/fleet/agent/` solo tiene paquetes vacíos.
- `pyproject.toml` ya declara `langgraph`, `langchain-anthropic` y `httpx`, y `import-linter` ya restringe LangGraph a `agent/infrastructure/agent_runtime` y el SDK a `agent/infrastructure/llm`.
- `.env.example` ya declara `LLM_*` y `ANTHROPIC_API_KEY`.

**Criterio:** alcance recortado a lo que pide la prueba: el agente responde con datos reales, dos breakers y un chat simple.

## Goals / Non-Goals

**Goals:**
- Responder la pregunta dorada con las placas correctas.
- Degradar de forma clara y rápida cuando falle el LLM o la API.
- Mantener el proveedor intercambiable por configuración.

**Non-Goals:**
- *Fallback* de LLM, memoria persistente, herramientas Should y evals multimodelo.

## Decisions

### 1. Capas del agente
| Capa | Contenido |
|---|---|
| `domain` | Value objects: `ChatMessage` (1–1.000 caracteres), `ToolName`, `ZoneType`, `Severity`, `Plate`; resultados resumidos `StoppedVehicle`, `VehicleStatus` y `ActiveAlert`; errores `DataUnavailable` y `AssistantUnavailable` |
| `application` | Caso de uso `AnswerFleetQuestion`, que emite eventos (`ToolCalled`, `ToolFinished`, `AnswerChunk`, `Done`, `Failed`). Herramientas en `application/tools/`, una por archivo, sin LangChain: validan los argumentos, llaman a `FleetQueryPort` y recortan a 50. Puertos: `AgentRuntime`, `FleetQueryPort`, `Clock` y `QuestionLimiter` |
| `infrastructure/agent_runtime` | `LangGraphRuntime`: grafo guard → agent → tools, `recursion_limit` derivado de 6 pasos, plazo total de 30 s. Envuelve las herramientas de `application` como herramientas del modelo y delimita sus resultados |
| `infrastructure/llm` | `ModelFactory` según `LLM_PROVIDER`: `openai` (por defecto, ADR-019) o `anthropic`, con `LLM_MODEL`, `LLM_TIMEOUT_S` y `LLM_MAX_OUTPUT_TOKENS`. Las llamadas pasan por el breaker del LLM |
| `infrastructure` | `HttpFleetQuery` (httpx, timeout de 3 s, un reintento dentro de los 5 s de la herramienta, breaker de `fleet-api`), con la sesión del operador como `Bearer` |
| `interfaces/http` | `POST /v1/chat` (SSE), dependencia de sesión (cookie verificada con la clave pública), `Origin`, límite por operador, `problem+json`, cabeceras y `/health` |
| `bootstrap` | Construye todo: un breaker por dependencia, compartido por todas las peticiones |

- **Prompt:** `agent/infrastructure/agent_runtime/prompts/system.v1.md`, con la fecha y hora actuales (del `Clock`) y los umbrales. Los resultados de las herramientas se envían como JSON dentro de `<tool_data>…</tool_data>`.

### 2. Circuit breaker (`fleet.shared.resilience.CircuitBreaker`)
- **Estados:** `closed` → `open` tras `failure_threshold` (5) fallos seguidos → `half_open` tras `reset_timeout_s` (30 s, medidos con el `Clock` inyectado), con una sola llamada de prueba: si tiene éxito vuelve a `closed`, y si falla vuelve a `open`.
- **Llamadas rechazadas:** con el breaker abierto, `call()` lanza `CircuitOpen` sin ejecutar nada, en menos de 1 ms.
- **Qué cuenta como fallo:** solo las excepciones que el adaptador declara transitorias (timeout, error de conexión, 5xx; en el LLM, timeout y 5xx o sobrecarga). Un 4xx no abre el breaker.
- **Cálculo (AUD-001):** con 5 fallos y timeouts de 3 s, el peor caso antes de abrir es de unos 15 s de preguntas lentas. Después, cada pregunta degrada en menos de 1 s hasta la prueba de los 30 s.

### 3. Sesión hacia `fleet-api`
- El agente verifica la cookie con la clave pública y reenvía el mismo token como `Authorization: Bearer` a `fleet-api`, que lo verifica de nuevo (B1). El agente no emite tokens ni tiene la clave privada.
- En `fleet-api`, la dependencia de sesión acepta la cookie o el `Bearer`. Si llegan los dos, gana la cookie.

### 4. Streaming
- La ruta adapta los eventos del caso de uso a SSE.
- La respuesta del LLM se emite en fragmentos `token` si el runtime los entrega en *streaming* (`stream_mode="messages"`); si no, en un solo `token`. El contrato no exige más.
- `done` lleva el uso de tokens si el proveedor lo informa.
- `conversation_id` solo se devuelve en el evento `conversation`: no hay memoria entre preguntas.

### 5. Dashboard
- `features/chat/`: un formulario y la lista de mensajes.
- Lee el SSE de `POST /v1/chat` con `fetch` (`EventSource` no admite POST), con `credentials: "include"` hacia una ruta relativa.
- Los reductores puros del chat aplican los eventos: texto plano, nombres de herramientas y mensaje degradado.

### 6. Compose y nginx
- **Servicio `agent`:** imagen del backend, `uvicorn fleet.agent.bootstrap:create_production_app --factory`.
  - Red `edge`, que llega a `fleet-api` y a internet; sin puertos publicados.
  - Secretos y variables: la clave pública de sesiones, `FLEET_API_URL=http://fleet-api:8000`, `LLM_*`, `OPENAI_API_KEY` (solo aquí; `ANTHROPIC_API_KEY` si se elige ese proveedor) y `ALLOWED_ORIGIN`.
  - Healthcheck de `/health`.
  - Si la clave del proveedor o `LLM_MODEL` están vacías, el servicio arranca igual: `/v1/chat` responde `assistant_unavailable` y `/health` informa `degraded`. Así el resto de la demo no depende de la clave.
- **nginx:** `location /v1/chat` hacia `agent:8000` con `proxy_buffering off`, y `X-Forwarded-For` sobrescrito como en `/v1/`.

## Risks / Trade-offs

- **[Riesgo] Las respuestas del modelo varían.** → Las pruebas usan un LLM falso con guion. La eval dorada con el modelo real se ejecuta en la verificación y su resultado se registra.
- **[Compromiso] Sin memoria entre preguntas.** → Aceptado: la prueba pide responder consultas, no mantener conversaciones.
- **[Riesgo] Costo del LLM en la demo.** → Límites de tokens y de preguntas por minuto.
- **[Compromiso] Límite de preguntas en memoria, por instancia.** → Hay una sola instancia del agente.

## Migration Plan

Sin migraciones. Se añade `ANTHROPIC_API_KEY` en `.env` y se ejecuta `make up`.
