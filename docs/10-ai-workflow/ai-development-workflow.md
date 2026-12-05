# Metodología de desarrollo asistido por IA

> Cómo se construye el sistema con un asistente de programación y cómo se audita y corrige el código que genera para cumplir Clean Architecture, resiliencia y seguridad.
> Herramienta: Claude Code. Evidencia: [registro de auditoría](../ai-audit/LOG.md).

## 1. Principios

1. **La IA es un desarrollador muy rápido, sin memoria y sin criterio sobre el negocio.** Lo que no está escrito en el repositorio no existe para ella: por eso la documentación (`docs/`, ADRs, `CLAUDE.md`) es parte del sistema, no un anexo.
2. **Especificación antes que código.** Problema → requisitos → decisiones → arquitectura → contratos → plan → código. Sin las etapas previas, la IA toma esas decisiones por su cuenta, en silencio.
3. **Las decisiones las toma una persona; la IA propone alternativas** con sus *trade-offs*.
4. **La IA propone, el harness verifica.** Ninguna afirmación de la IA ("funciona", "ya lo probé") cuenta como verificación.
5. **Cada error de la IA se convierte en una regla**, y si es posible, en una verificación automática.

## 2. El sistema de trabajo

```mermaid
flowchart TB
  CTX["Contexto<br/>CLAUDE.md (raíz + componente) · ADRs · glosario · docs de diseño"] --> AI["Claude Code"]
  CMD["Comandos<br/>/plan-feature · /review · /audit-entry"] --> AI
  AI --> HK["Hooks (en cada edición)<br/>protección de archivos · formato · lint"]
  HK --> SUB["Subagentes revisores (contexto limpio)<br/>architecture-guardian · streaming-resilience-reviewer · security-reviewer"]
  SUB --> CI["CI determinista<br/>lint · tipos · import-linter · pruebas · contratos · checkov · gitleaks · trivy"]
  CI --> H["Revisión humana<br/>¿lo entiendo? ¿cumple el diseño?"]
  H -->|"hallazgo"| LOG["docs/ai-audit/LOG.md"]
  LOG -->|"nueva regla"| CTX
  LOG -->|"nueva verificación"| CI
```

| Capa | Archivos | Qué aporta |
|---|---|---|
| Contexto | [`CLAUDE.md`](../../CLAUDE.md), `services/backend/CLAUDE.md`, `apps/*/CLAUDE.md`, [ADRs](../02-adr/README.md), [glosario](../01-problem/glossary.md) | Reglas de arquitectura, datos, resiliencia, seguridad, LLM e IaC; decisiones que no se rediscuten |
| Comandos | [`.claude/commands/`](../../.claude/commands/) | Flujo repetible: planear, revisar, registrar hallazgos |
| Hooks | [`.claude/hooks/`](../../.claude/hooks/), [`.claude/settings.json`](../../.claude/settings.json) | Bloquean ediciones a `.env`, claves, lockfiles y migraciones existentes; formatean y pasan el linter tras cada edición; permisos mínimos (sin `git push`, sin leer secretos) |
| Subagentes | [`.claude/agents/`](../../.claude/agents/) | Revisión especializada con contexto limpio: no comparten el "sesgo" del agente que escribió el código |
| Harness | Workflows de CI, `Makefile`, `import-linter`, pre-commit | Verificación determinista e independiente de la IA |
| Memoria del proceso | [`docs/ai-audit/LOG.md`](../ai-audit/LOG.md) | Evidencia de auditoría y origen de nuevas reglas |

## 3. Ciclo por funcionalidad

| Paso | Quién | Cómo |
|---|---|---|
| 1. Planear | IA propone, persona aprueba | `/plan-feature <bloque>`: criterios, archivos por capa, tareas < 300 líneas con su prueba, riesgos, subagentes; **sin código** |
| 2. Implementar | IA | Una tarea a la vez; prueba primero; los hooks formatean y pasan el linter en cada edición |
| 3. Verificar | Harness | `make check` (o el del componente) con la salida visible |
| 4. Revisar | Subagentes + persona | `/review`: tabla consolidada de hallazgos por severidad, con el control de SECURITY.md o el ADR que se viola |
| 5. Corregir | IA, con aprobación | Refactor de los hallazgos bloqueantes y mayores |
| 6. Registrar | IA redacta, persona aprueba | `/audit-entry` si el hallazgo revela un patrón de error de la IA → nueva regla en `CLAUDE.md` |
| 7. Commit | Persona | Commit pequeño que referencia el requisito (`RF-xx`) |

## 4. Qué se audita (y cómo se detecta)

| Patrón típico de error de la IA | Regla | Detección automática |
|---|---|---|
| Lógica de negocio en routers o consumidores; frameworks en el dominio | Clean Architecture | `import-linter`, `architecture-guardian` |
| Auto-commit de Kafka o commit antes de persistir | Commit tras persistir | `streaming-resilience-reviewer`, prueba de reinicio del procesador |
| Inserciones fila por fila; SQL con f-strings | Lotes, SQL parametrizado | `ruff` (reglas `S`), revisor |
| `datetime` sin zona horaria | UTC con zona horaria | Revisor, pruebas con reloj falso |
| Llamadas sin timeout; reintentos infinitos | Timeouts y reintentos acotados | Revisor, pruebas de caos |
| Clientes bloqueantes en código async | Nada bloqueante en async | Revisor |
| `vehicle_id` tomado del cuerpo; tokens en URL o `localStorage` | ADR-017 | `security-reviewer`, pruebas de abuso, ESLint |
| `dangerouslySetInnerHTML` con salida del LLM | Render sin HTML crudo | ESLint `react/no-danger` |
| APIs de librerías inventadas; paquetes inexistentes | Dependencias aprobadas | Hook de lockfiles, `security-reviewer`, `trivy` |
| IaC insegura (puertos abiertos, sin cifrado) | Reglas de IaC | `checkov` |
| Cifras de dimensionamiento "a ojo" | Cálculos escritos | `streaming-resilience-reviewer` |
| Pruebas que solo prueban mocks | Fakes, comportamiento | Revisor de la persona, `/review` |

## 5. Evidencia de auditoría

Cada entrada de [`LOG.md`](../ai-audit/LOG.md) documenta: qué generó la IA, el escenario de falla concreto, cómo se detectó, el refactor aplicado y la regla resultante. Ejemplos:

- **AUD-001:** intervalo de *chunk* elegido sin cálculo → regla "toda cifra de dimensionamiento se justifica".
- **AUD-002:** zonas de disponibilidad dinámicas en Terraform (detectado por `checkov`) → regla y verificación automática.

## 6. Paralelismo con agentes

Una vez congelados los contratos (`contracts/`, [api.md](../05-data/api.md)), el móvil puede desarrollarse en una segunda sesión de Claude Code en su propio *worktree* de git, mientras el backend avanza en la principal. Condiciones: cada sesión lee los mismos `CLAUDE.md` y contratos, y **todo lo que entra a la rama principal pasa por `/review` y por revisión humana**.

## 7. Qué no se delega en la IA

- Las decisiones de arquitectura (ADRs) y su aceptación.
- La aprobación de dependencias nuevas.
- La aceptación final de cada cambio: si quien integra no puede explicarlo, no está terminado.
- Cualquier acción con efectos fuera del repositorio (push, publicación, despliegue).
