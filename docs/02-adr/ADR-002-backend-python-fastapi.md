# ADR-002: Backend en Python con FastAPI (async)

- **Estado:** Aceptado
- **Fecha:** 2026-12-05
- **Relacionado con:** ADR-001 (monorepo), ADR-003 (Kafka), ADR-007 (LangGraph)

## Contexto

El backend tiene cuatro procesos con perfiles distintos: ingesta HTTP (I/O), procesador de streams (I/O + CPU moderada), API de lectura con SSE (I/O) y agente de IA (I/O + ecosistema de LLM). El agente depende del ecosistema de IA.

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| **Python + FastAPI** | Ecosistema de IA nativo (LangGraph, SDKs). Async con `asyncio`. Pydantic para validación estricta. OpenAPI automático. Productividad | Un solo hilo de cálculo por proceso (GIL): límite en tareas de CPU |
| Go | Concurrencia y rendimiento por núcleo excelentes | Ecosistema de agentes inmaduro; dos lenguajes si el agente sigue en Python |
| Node.js (TypeScript) | Mismo lenguaje que el dashboard | Ecosistema de streaming y geoespacial menos sólido para este caso |

## Decisión

**Python con FastAPI para los cuatro procesos**, en un solo proyecto con cuatro módulos.

### Por qué el límite de CPU no bloquea el MVP

- **Ingesta:** con lotes de 500 puntos, 1.000 puntos/s son unas 2 peticiones/s (unas 20/s en pico). Es trabajo de I/O.
- **Procesador:** procesa por lotes; el cálculo de zonas usa una librería geométrica escrita en C, y el trabajo pesado de consultas lo hace PostGIS. Escala horizontalmente con las 12 particiones de Kafka.
- **API y agente:** I/O puro.

## Consecuencias

- ✅ Un solo lenguaje y un solo conjunto de herramientas de calidad para el backend.
- ✅ Validación estricta y documentación OpenAPI sin esfuerzo adicional.
- ⚠️ **Criterio de salida medible:** si en la prueba de carga el lag del grupo de consumidores no se estabiliza con la escala objetivo usando 12 instancias del procesador, se reescribe **solo el procesador** en Go. El contrato es Kafka + JSON Schema, así que el resto no cambia.
- 📝 Regla: nada bloqueante en código async (`CLAUDE.md`).
