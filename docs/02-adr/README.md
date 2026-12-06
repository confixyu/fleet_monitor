# Registro de decisiones de arquitectura (ADRs)

> Los agentes de IA deben leer este índice antes de proponer tecnologías. Una decisión **Aceptada** no se discute en una tarea de implementación: si hay que cambiarla, se crea un ADR nuevo que la reemplace.

| ADR | Decisión | Estado |
|---|---|---|
| [001](ADR-001-monorepo.md) | Monorepo | ✅ Aceptado |
| [002](ADR-002-backend-python-fastapi.md) | Backend en Python + FastAPI (async), con criterio de salida para el procesador | ✅ Aceptado |
| [003](ADR-003-bus-de-eventos-kafka.md) | Apache Kafka (KRaft) como bus de eventos | ✅ Aceptado (cliente Python: `aiokafka`) |
| [004](ADR-004-persistencia-timescaledb-postgis.md) | PostgreSQL + TimescaleDB + PostGIS, "Postgres primero", criterios de hypertable | ✅ Aceptado |
| 005 | Estado actual en tabla `vehicle_state` (sin Redis) | ✅ Resuelto dentro de ADR-004 |
| [006](ADR-006-tiempo-real-sse.md) | SSE con agregación por segundo para el dashboard | ✅ Aceptado |
| [007](ADR-007-framework-agente-langgraph.md) | LangGraph, aislado como adaptador | ✅ Aceptado |
| [008](ADR-008-llm-claude-independiente-del-proveedor.md) | LLM independiente del proveedor (proveedor principal modificado por ADR-019) | ✅ Aceptado; proveedor principal reemplazado por ADR-019 |
| [009](ADR-009-dashboard-react.md) | Dashboard en React + TS, servido con nginx en el mismo origen | ✅ Aceptado |
| [010](ADR-010-app-movil-flutter.md) | App móvil en Flutter + drift (SQLite) | ✅ Aceptado |
| [011](ADR-011-ingesta-https-por-lotes.md) | Ingesta por HTTPS en lotes | ✅ Aceptado |
| [012](ADR-012-contratos-json-schema.md) | Contratos con JSON Schema versionado + AsyncAPI | ✅ Aceptado |
| [013](ADR-013-circuit-breaker.md) | Circuit breaker propio y probado en `fleet.shared` | ✅ Aceptado |
| [014](ADR-014-observabilidad.md) | Logs estructurados, métricas Prometheus, trazas OpenTelemetry | ✅ Aceptado |
| [015](ADR-015-iac-terraform-aws.md) | Ejecución local (Docker Compose) + Terraform mínimo validado en CI, sin desplegar | ✅ Aceptado |
| [016](ADR-016-carga-y-caos-k6.md) | k6 como simulador y herramienta de carga y caos | ✅ Aceptado |
| [017](ADR-017-modelo-de-seguridad.md) | Seguridad: TLS, JWT Ed25519 por dispositivo, sesión en cookie, límites de consumo | ✅ Aceptado |
| [018](ADR-018-inyeccion-de-dependencias.md) | Inyección de dependencias manual por constructor con composition root (`bootstrap.py`), sin librería contenedora | ✅ Aceptado |
| [019](ADR-019-openai-como-proveedor-llm-principal.md) | OpenAI como proveedor LLM principal; Anthropic seleccionable por `LLM_PROVIDER` | ✅ Aceptado |
