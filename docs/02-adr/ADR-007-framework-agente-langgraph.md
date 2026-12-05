# ADR-007: Usar LangGraph para el agente operativo, aislado como adaptador

- **Estado:** Aceptado
- **Fecha:** 2026-12-05
- **Relacionado con:** ADR-004 (checkpoints en Postgres), ADR-008 (independencia del LLM)

## Contexto

El agente responde preguntas en lenguaje natural sobre el estado de la flota (por ejemplo, "¿Qué vehículos llevan detenidos más de 20 minutos en zonas críticas?"), llamando herramientas de solo lectura. Debe ser:

- **Auditable:** saber qué herramienta llamó, con qué argumentos y qué recibió.
- **Acotado:** límite de pasos, de tiempo y de tokens.
- **Resiliente:** si falla una herramienta o el LLM, degradar sin inventar.
- **Probable con evals:** comportamiento verificable con un conjunto de preguntas de referencia.
- **Independiente del proveedor de LLM** (ADR-008).

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| **LangGraph** | Grafo explícito (nodos y aristas visibles y dibujables). Estado persistible con checkpointer en Postgres. *Streaming* de eventos y tokens. Límite de recursión incorporado. Interfaz de modelos neutral (apoya ADR-008) | Ecosistema LangChain con cambios de API frecuentes. Curva de aprendizaje |
| Semantic Kernel | Buen modelo de plugins | Ecosistema más fuerte en .NET que en Python |
| Pydantic AI | Tipado fuerte, ligero, afín a FastAPI | Menos maduro para flujos con estado y persistencia |
| Bucle propio de *tool calling* | Control total, cero dependencias | Hay que construir y mantener *streaming*, persistencia y límites |

## Decisión

**LangGraph, confinado en la capa de infraestructura del Agent Service.**

### Fronteras (Clean Architecture)

```
services/agent/src/fleet_agent/
├── domain/                     # Conceptos puros: Question, Answer, AgentEvent
├── application/
│   ├── answer_fleet_question.py   # caso de uso
│   ├── ports.py                   # AgentRuntime, FleetQueryPort (Protocols)
│   └── tools/                     # herramientas como funciones async puras + esquemas neutrales
├── infrastructure/
│   ├── agent_runtime/langgraph_runtime.py  # ÚNICO lugar que importa langgraph
│   ├── llm/model_factory.py                # ÚNICO lugar que conoce proveedores (ADR-008)
│   └── fleet_query/http_client.py          # httpx + timeout + circuit breaker
├── interfaces/http/chat_router.py          # POST /v1/chat → SSE
└── bootstrap.py
```

- Las **herramientas se definen una sola vez** en `application/tools/`, sin dependencias de LangChain. El adaptador las envuelve como herramientas de LangGraph.
- El caso de uso depende del puerto `AgentRuntime` (por ejemplo, `ask(question, conversation_id) -> AsyncIterator[AgentEvent]`), no de LangGraph.

### Grafo del MVP

```mermaid
flowchart LR
  S((START)) --> A[agent<br/>LLM con herramientas]
  A -->|"¿pidió herramientas?"| T[tools<br/>ejecución con timeout + breaker]
  T --> A
  A -->|"respuesta final"| E((END))
```

| Límite | Valor |
|---|---|
| Máximo de pasos (límite de recursión) | 6 |
| Timeout total por pregunta | 30 s |
| Timeout por herramienta | 5 s |
| Tokens máximos de salida | Por configuración (ADR-008) |

- **Checkpointer en Postgres** (esquema `agent`, ADR-004) para la memoria corta de cada conversación.
- **Streaming al dashboard** por SSE: tokens + eventos "usando herramienta X" (transparencia para el operador).

## Consecuencias

- ✅ El razonamiento del agente es inspeccionable (grafo + eventos + trazas).
- ✅ Las herramientas y el caso de uso se prueban sin LangGraph y sin LLM (con fakes).
- ⚠️ LangChain y LangGraph cambian rápido: **fijar versiones** y actualizarlas de forma deliberada, con las evals como red de seguridad.
- ↩️ **Plan de salida:** solo `infrastructure/agent_runtime/` conoce LangGraph. Cambiar a Pydantic AI o a un bucle propio significa reescribir un adaptador, no el servicio.
- 📝 **Regla para la IA (verificada con `import-linter`):** "Solo `infrastructure/agent_runtime/` importa `langgraph` o `langchain*`. Las herramientas son de solo lectura y tipadas. Nunca exponer SQL libre al LLM."
