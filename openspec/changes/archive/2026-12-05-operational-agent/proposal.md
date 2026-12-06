# Proposal

## Why

La prueba pide un **agente operativo** integrado en el backend que consulte el estado actual de los vehículos y responda en lenguaje natural, por ejemplo: "¿Qué vehículos llevan detenidos más de 20 minutos en zonas críticas?". También pide **circuit breakers en la comunicación entre microservicios** y un **chat con la IA** en el dashboard. Hoy la flota se ve en el mapa, pero no se puede preguntar por ella, y ningún servicio llama a otro con un breaker.

Es el change 4 del orden de entrega (`docs/01-problem/requirements.md` §6). Implementa:
- **Requisitos:** RF-23 (detenidos y filtros), RF-30, RF-31, RF-32, RF-33, RNF-06 y RNF-10.
- **Controles:** A1–A5, más B1, B5, B6 y `/health` para el servicio nuevo.
- **Decisiones que aplica:** ADR-007 (LangGraph), ADR-008 (LLM por configuración; el *fallback* quedó en Could), ADR-019 (OpenAI como proveedor principal, Anthropic seleccionable) y ADR-017 (sesión del operador reenviada a `fleet-api`). El diseño de fondo está en `docs/08-agent/agent-design.md`.

## What Changes

- **`fleet-api`, lectura para el agente:**
  - `GET /v1/vehicles/stopped?min_minutes=&zone_type=`: vehículos detenidos al menos esos minutos, con `stopped_for_minutes` y zona.
  - `GET /v1/vehicles?plate=`: búsqueda exacta por placa.
  - `GET /v1/alerts?severity=`: filtro por severidad.
  - La sesión se acepta también como `Authorization: Bearer`, para la llamada servicio a servicio del agente, con las mismas reglas que la cookie.
- **`agent` (nuevo servicio):** `POST /v1/chat` con respuesta SSE (`conversation`, `tool_call`, `tool_result`, `token`, `done`, `error`).
  - **Grafo LangGraph:** guarda de límites → LLM → herramientas.
  - **Herramientas Must, tipadas y de solo lectura (A1):** `find_stopped_vehicles`, `get_vehicle_status` y `list_active_alerts`. Llaman a `fleet-api` con la sesión del operador y devuelven resultados acotados (máximo 50).
  - **Prompt versionado:** inyecta la fecha y hora actuales y declara los resultados de las herramientas como datos no confiables (A2).
  - **Límites (A3):** 6 pasos, 30 s en total, 5 s por herramienta, tokens de salida por configuración, 10 preguntas por minuto por operador y mensajes de 1 a 1.000 caracteres.
  - **Dos circuit breakers:** agente → `fleet-api` y agente → LLM, con un `CircuitBreaker` nuevo en `fleet.shared.resilience` (puro, reloj inyectado). Con un breaker abierto, la respuesta degrada con `data_unavailable` o `assistant_unavailable` (RF-33) y el resto del sistema sigue funcionando (RNF-06).
  - **Proveedor y modelo solo por configuración (`LLM_*`, RNF-10).** LangGraph solo en `infrastructure/agent_runtime` y el SDK solo en `infrastructure/llm`.
  - **Logs (A4):** sin el texto de la pregunta ni los resultados de las herramientas.
- **Dashboard:** panel de chat con la respuesta como texto plano, sin HTML (A5); muestra qué herramienta usó (RF-32) y el mensaje degradado si el asistente no está disponible.
- **Compose y nginx:** servicio `agent` en la red `edge`, que llega a `fleet-api` y a internet para el LLM, sin puertos publicados. Recibe solo la clave pública de sesiones y la clave del proveedor (`OPENAI_API_KEY`). nginx enruta `/v1/chat` al agente, sin búfer.

**Fuera de alcance**, recortado a lo que pide la prueba:
- El *fallback* del LLM a otro proveedor (ya en Could).
- La memoria de conversación persistente: cada pregunta es independiente, sin checkpointer ni esquema `agent`, y por tanto sin secreto de base de datos para el agente.
- Las herramientas Should (`fleet_summary`, `get_vehicle_track`) y sus endpoints.
- Las evals contra varios modelos. La eval dorada #1 (RF-31) se ejecuta con el modelo real en la verificación, y las demás se cubren con un LLM falso con guion en las pruebas.

**Riesgos y casos borde:**
- **Inyección indirecta:** los datos de las herramientas van delimitados y declarados como no confiables, y las herramientas no pueden escribir.
- **Costo y abuso:** límites de pasos, tokens y preguntas por minuto.
- **Dependencias caídas:** con los breakers abiertos, la degradación llega en menos de 1 s.
- **Datos personales:** al LLM solo van los campos necesarios, y los logs no guardan preguntas ni resultados.
- **ID del modelo:** sale de `LLM_MODEL`, nunca del código.

**Revisores:** `architecture-guardian`, `security-reviewer` (agente, prompt, sesión reenviada, Compose y nginx) y `streaming-resilience-reviewer` (breakers, timeouts y SSE).

**Dependencias nuevas:** `langchain-openai` 1.8.7 (aprobada con ADR-019; trae `openai` ≥ 2.45 y `tiktoken`). Se usan también `langgraph`, `langchain-anthropic` y `httpx`, ya aprobadas. El dashboard no añade paquetes. En `.env` hacen falta `OPENAI_API_KEY` y `LLM_MODEL`.

## Capabilities

### New Capabilities

- `operational-agent`: preguntas en lenguaje natural sobre la flota, con herramientas de solo lectura, límites, circuit breakers y degradación.

### Modified Capabilities

- `fleet-read-api`: consulta de vehículos detenidos, búsqueda por placa, filtro de alertas por severidad y sesión por `Bearer` para el agente.
- `operator-dashboard`: chat con el asistente.

## Impact

- **Código:**
  - `services/backend/src/fleet/agent/**`, en sus 4 capas y `bootstrap.py`.
  - `fleet_api`: rutas y repositorio de lectura.
  - `fleet.shared.resilience`: el `CircuitBreaker`.
  - `apps/dashboard/src/features/chat/`.
- **Infraestructura:** `infra/docker-compose.yml` (`agent`), `apps/dashboard/nginx.conf` (`/v1/chat`) y `.env.example`.
- **Base de datos:** sin migraciones.
- **Contratos:** sin cambios.
