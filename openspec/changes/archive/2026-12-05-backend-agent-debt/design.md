# Design

## Context

Deuda D1 de `operator-dashboard` y D1, D2 y D5 de `operational-agent`.

## Goals / Non-Goals

**Goals:** cerrar esa deuda con cambios pequeños y probados.

**Non-Goals:** el resto de la deuda.

## Decisions

1. **Red `app`:** `internal: true`. `fleet-api` está en `backend` (base de datos y Kafka) y en `app`; `agent` en `app` y en `edge` (salida a internet); `dashboard` en `edge` y en `app`.
   - **Red `ingest`:** `internal: true`, solo `ingestion` y `kafka`. `ingestion` sale de `backend`: solo necesita Kafka. Sin esto, `ingestion` y `fleet-api` seguían compartiendo `backend` (lo detectó la verificación de la tarea 2.1). nginx ya resuelve por DNS en cada petición (AUD-015), así que no cambia.
2. **Herramientas por paso:** en el nodo de herramientas del grafo (`graph.py`), las llamadas a partir de la quinta reciben un `ToolMessage` de error `too_many_tools` sin ejecutarse. La constante `MAX_TOOL_CALLS_PER_STEP = 4` se toma de la configuración (`AGENT_MAX_TOOLS_PER_STEP`).
3. **Truncado:** en `tool_bridge`, antes de serializar, los campos de texto de origen externo (`zone.name`, `plate`) se cortan a 80 caracteres con `…`.
4. **Validación:** un validador de `AgentSettings` (Pydantic) lanza un error si `llm_timeout_s >= agent_deadline_s`.

## Risks / Trade-offs

- **[Riesgo] Un servicio que dependiera de alcanzar `fleet-api` por `edge`.** → Solo lo usan `dashboard` y `agent`; se verifica con `make up` y las rutas.

## Migration Plan

`make up` recrea las redes.
