# Documentación de Fleet Monitor

> Índice de la documentación formal del MVP. Cada documento tiene **una sola responsabilidad**: los demás lo enlazan en lugar de repetirlo.
> Las decisiones (el *porqué*) viven en los ADRs; el resto de documentos describen el *qué* y el *cómo*.

## Cómo leer esta documentación

| Si quieres… | Empieza por |
|---|---|
| Entender el problema y el alcance | [00 · Enunciado](00-challenge.md) → [01 · Problema](01-problem/problem-statement.md) → [01 · Requisitos](01-problem/requirements.md) |
| Entender la solución en 10 minutos | [Design doc](design-doc.md) → [03 · Arquitectura](03-architecture/README.md) |
| Revisar Clean Architecture, DDD y SOLID | [03 · Diseño del dominio](03-architecture/domain-design.md) + [03 · Guía del backend](03-architecture/backend-guidelines.md) + [03 · Componentes](03-architecture/README.md#5-componentes-c4-nivel-3-estructura-interna-de-cada-servicio) |
| Saber por qué se eligió cada tecnología | [02 · Índice de ADRs](02-adr/README.md) |
| Revisar el manejo de datos (Kafka y TimescaleDB) | [05 · Modelo de datos](05-data/data-model.md) → [05 · Procesamiento](05-data/stream-processing.md) → [Contratos](../contracts/README.md) |
| Revisar la estrategia móvil | [07 · Offline-first](07-mobile/offline-first.md) → [07 · CI/CD móvil](07-mobile/mobile-cicd.md) |
| Revisar la seguridad | [04 · Seguridad](04-security/SECURITY.md) + [ADR-017](02-adr/ADR-017-modelo-de-seguridad.md) |
| Ver cómo se trabajó con IA | [10 · Desarrollo con IA](10-ai-workflow/ai-development-workflow.md) → [Registro de auditoría](ai-audit/LOG.md) |
| Ejecutar la demo | [09 · Runbook de demo](09-operations/demo-runbook.md) |

## Mapa completo

| # | Documento | Contenido |
|---|---|---|
| — | [design-doc.md](design-doc.md) | Design doc: resumen, contexto, decisiones, arquitectura, base de datos, idempotencia, resiliencia, seguridad y estabilidad |
| 00 | [challenge.md](00-challenge.md) | Enunciado original |
| 01 | [problem-statement.md](01-problem/problem-statement.md) | Contexto, actores, alcance, supuestos, riesgos |
| 01 | [requirements.md](01-problem/requirements.md) | Requisitos funcionales con ID, historias y criterios de aceptación, requisitos no funcionales, capacidad |
| 01 | [glossary.md](01-problem/glossary.md) | Lenguaje ubicuo |
| 02 | [ADRs](02-adr/README.md) | 18 decisiones de arquitectura |
| 03 | [architecture/README.md](03-architecture/README.md) | Vista general: C4 (contexto, contenedores, componentes), atributos de calidad |
| 03 | [domain-design.md](03-architecture/domain-design.md) | DDD (bounded contexts, mapa de contextos, agregado, invariantes, eventos) y SOLID |
| 03 | [backend-guidelines.md](03-architecture/backend-guidelines.md) | Guía del backend: modularidad, inyección de dependencias, SOLID en el código, idioma, buenas prácticas |
| 03 | [flows.md](03-architecture/flows.md) | Diagramas de secuencia de los flujos principales |
| 03 | [resilience.md](03-architecture/resilience.md) | Circuit breakers, timeouts, reintentos, degradación, modos de falla |
| 03 | [local-environment.md](03-architecture/local-environment.md) | Topología de Docker Compose: servicios, puertos, redes, secretos |
| 03 | [cloud.md](03-architecture/cloud.md) | Arquitectura de nube objetivo (AWS) |
| 04 | [SECURITY.md](04-security/SECURITY.md) | Modelo de amenazas, controles y casos de abuso |
| 05 | [data-model.md](05-data/data-model.md) | Esquemas SQL, hypertable, roles, retención |
| 05 | [stream-processing.md](05-data/stream-processing.md) | Lógica del procesador: idempotencia, estado, detenciones, zonas, alertas, datos tardíos |
| 05 | [api.md](05-data/api.md) | API REST y SSE |
| — | [contracts/](../contracts/README.md) | JSON Schema y AsyncAPI (fuente de verdad de los mensajes) |
| 06 | [testing-strategy.md](06-testing/testing-strategy.md) | Pirámide de pruebas, carga y caos, evals, puertas de CI |
| 07 | [offline-first.md](07-mobile/offline-first.md) | Estrategia offline-first de la app del conductor |
| 07 | [mobile-cicd.md](07-mobile/mobile-cicd.md) | GitHub Actions + Fastlane |
| 08 | [agent-design.md](08-agent/agent-design.md) | Agente operativo: grafo, herramientas, guardrails, evals |
| 09 | [observability.md](09-operations/observability.md) | Logs, métricas, salud |
| 09 | [demo-runbook.md](09-operations/demo-runbook.md) | Cómo levantar, demostrar, probar carga y caos |
| 10 | [ai-development-workflow.md](10-ai-workflow/ai-development-workflow.md) | Metodología de desarrollo asistido por IA |
| — | [ai-audit/LOG.md](ai-audit/LOG.md) | Hallazgos en código generado por IA y reglas derivadas |
| — | [PLAN.md](PLAN.md) | Plan de trabajo y priorización MoSCoW |

## Convenciones

- Idioma de la documentación: español.
- Idioma del código: **inglés**. Incluye identificadores, comentarios, docstrings, logs, mensajes de error, nombres de pruebas, tablas, tópicos, endpoints y commits (ver [glosario](01-problem/glossary.md) y [backend-guidelines.md §4](03-architecture/backend-guidelines.md#4-idioma-del-código-inglés)).
- Los entregables (README, `docs/`, código) describen el sistema por sí mismo: sin secciones ni frases dirigidas a la evaluación del reto ("cómo responde a la evaluación", "criterio de evaluación", "el evaluador ve…").
- Diagramas: Mermaid, para que se versionen con el código.
- Marcas de prioridad: **Must / Should / Could / Won't** (priorización MoSCoW del MVP).
- Una afirmación de capacidad o rendimiento siempre va acompañada de su cálculo o de la prueba que la verifica.
