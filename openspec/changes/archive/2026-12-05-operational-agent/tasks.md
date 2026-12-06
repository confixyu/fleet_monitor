# Tasks

> Las rutas del backend son relativas a `services/backend/`. En cada tarea se escribe primero la prueba y se ve fallar por una aserción (AUD-011). Ninguna tarea supera las 300 líneas de cambio.

## 1. Piezas compartidas y `fleet-api`

- [x] 1.1 `CircuitBreaker` en `fleet.shared.resilience`, con reloj inyectado. Pruebas en `tests/unit/shared/test_circuit_breaker.py`:
  - abre tras 5 fallos transitorios seguidos;
  - abierto, rechaza sin ejecutar;
  - tras 30 s deja pasar una sola prueba, que cierra si tiene éxito y reabre si falla;
  - un error no transitorio no cuenta.
- [x] 1.2 `fleet-api`: `GET /v1/vehicles/stopped`, `plate` en `/v1/vehicles`, `severity` en `/v1/alerts` y sesión por `Bearer`.
  - **Pruebas de API:** 422 por argumentos inválidos; `Bearer` válido → 200; token de dispositivo por `Bearer` → 401.
  - **Pruebas de integración del repositorio:** detenidos por minutos y tipo de zona, y búsqueda por placa.

  Verificar con `make check` y `make test-integration`.

## 2. Agente: dominio y aplicación

- [x] 2.1 Dominio y las tres herramientas en `application/tools/` con un `FleetQueryPort` falso. Pruebas:
  - los argumentos inválidos no llaman al puerto;
  - los resultados quedan recortados a 50;
  - `DataUnavailable` se convierte en "datos no disponibles".
- [x] 2.2 `AnswerFleetQuestion` con un `AgentRuntime` falso y un `QuestionLimiter`. Pruebas:
  - la secuencia de eventos;
  - la undécima pregunta en un minuto se rechaza;
  - `AssistantUnavailable` se convierte en `Failed(assistant_unavailable)`.

## 3. Agente: infraestructura e interfaz

- [x] 3.1 `HttpFleetQuery` (httpx, `Bearer`, timeout y reintento dentro del presupuesto, breaker). Pruebas con `httpx.MockTransport`:
  - la cabecera `Bearer`;
  - un 5xx o un timeout cuentan para el breaker y un 4xx no;
  - con el breaker abierto no hay llamada HTTP.
- [x] 3.2 `LangGraphRuntime`, `ModelFactory` y el prompt `system.v1.md`. Pruebas con un modelo de chat falso con guion (`langchain_core`):
  - la pregunta dorada llama a `find_stopped_vehicles(min_minutes=20, zone_type="critical")`;
  - el límite de 6 pasos da `limit_exceeded`;
  - el resultado de la herramienta llega dentro de `<tool_data>`;
  - el prompt contiene la fecha actual;
  - con el breaker del LLM abierto, `assistant_unavailable` llega en menos de 1 s.
- [x] 3.3 `interfaces/http` y `bootstrap.py`: `POST /v1/chat` (SSE), sesión, `Origin`, límite por operador, `problem+json`, cabeceras y `/health` (`degraded` sin clave del LLM). Pruebas de API:
  - 401 sin cookie; 403 con otro origen; 422 por mensaje vacío o largo; 429 en la undécima pregunta;
  - el orden de los eventos SSE;
  - logs sin la pregunta ni los resultados (A4).

  Verificar con `make check`, incluido `make lint-imports`.

- [x] 3.4 Proveedor OpenAI (ADR-019): añadir `langchain-openai==1.8.7` con `uv add` (lockfile generado por la herramienta), rama `openai` en `ModelFactory` (por defecto) junto a `anthropic`, y `langchain_openai`/`openai` en el contrato de `import-linter` del SDK. Pruebas: la fábrica construye el modelo de cada proveedor con `LLM_MODEL`, timeout y tokens de la configuración, y falla de forma controlada (`assistant_unavailable`) si falta la clave o el modelo. Verificar con `make check`.

## 4. Dashboard

- [x] 4.1 `features/chat/`: reductores puros de los eventos del chat, cliente `fetch` con lectura de SSE y el panel integrado en el dashboard. Pruebas:
  - A5: una respuesta con `<img onerror>` se muestra como texto;
  - se muestra la herramienta usada;
  - el mensaje degradado con `assistant_unavailable`;
  - la ruta relativa con `credentials`.

  Verificar con `make dashboard-test`.

## 5. Contenedores y entorno

- [x] 5.1 Servicio `agent` en `infra/docker-compose.yml` (red `edge`, solo la clave pública de sesiones y la clave del proveedor, healthcheck), `location /v1/chat` en `apps/dashboard/nginx.conf` y `.env.example` actualizado. Verificar:
  - `make up` con todo `healthy`;
  - `curl` a `/v1/chat` sin cookie → 401.

## 6. Verificación final

- [x] 6.1 Ejecutar y mostrar `make check`, `make test-integration`, `make dashboard-test` y `openspec validate operational-agent --strict`.
- [x] 6.2 Escenarios en el navegador real (AUD-014), con `make load` (`STOP_ALERT_MINUTES=2`) con `OPENAI_API_KEY` y `LLM_MODEL` configurados:
  - la pregunta dorada adaptada al umbral de la demo ("más de 2 minutos en zonas críticas") responde con las placas de la base de datos;
  - el chat muestra la herramienta usada;
  - con `fleet-api` detenida, el agente responde "datos no disponibles" y luego se abre el breaker;
  - sin clave del LLM o con su breaker abierto, aparece `assistant_unavailable` mientras el mapa sigue en vivo;
  - la consola del navegador queda sin errores.

  Registrar los resultados en `verification.md`.

## Workflow follow-up

- `/review` en una sola ronda: `architecture-guardian` (Opus), y `security-reviewer` y `streaming-resilience-reviewer` (Sonnet). Se corrigen los hallazgos bloqueantes y mayores; los menores quedan como deuda en `review.md`.
- `/audit-entry` si aplica, `/openspec-archive-change` y un solo commit.
