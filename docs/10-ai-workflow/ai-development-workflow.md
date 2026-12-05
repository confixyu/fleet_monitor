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
  OS["OpenSpec<br/>config.yaml · changes/ · specs/"] --> AI
  CMD["Comandos<br/>/openspec-propose · /openspec-apply-change · /review · /audit-entry · /openspec-archive-change"] --> AI
  AI --> P1["1. Proponer<br/>proposal · specs · design · tasks"]
  P1 -->|"aprobación"| P2["2. Implementar<br/>/openspec-apply-change"]
  P2 --> HK["Hooks (en cada edición)<br/>protección de archivos · formato · lint"]
  HK --> P3["3. Verificar<br/>verify-change: make check<br/>(incluye openspec validate y doctor)"]
  P3 --> P4["4. Revisar<br/>/review"]
  P4 --> SUB["Subagentes revisores (contexto limpio)<br/>architecture-guardian · streaming-resilience-reviewer · security-reviewer"]
  SUB --> REV["openspec/changes/&lt;nombre&gt;/review.md<br/>tabla de hallazgos y veredicto"]
  REV --> H["Revisión humana<br/>¿lo entiendo? ¿cumple el diseño?"]
  H -->|"hallazgos abiertos"| P5["5. Corregir<br/>con aprobación"]
  P5 --> P3
  H -->|"sin hallazgos bloqueantes ni mayores"| P6["6. Registrar<br/>/audit-entry si aplica"]
  P6 -->|"hallazgo"| LOG["docs/ai-audit/LOG.md"]
  LOG -->|"nueva regla"| CTX
  LOG -->|"nueva verificación"| CI
  P6 --> P7["7. Archivar<br/>confirm-review + aprobación"]
  P7 --> P8["8. Commit único<br/>con aprobación"]
  P8 -->|"push"| CI["CI determinista<br/>lint · tipos · import-linter · pruebas · contratos · checkov · gitleaks · trivy"]
```

| Capa | Archivos | Qué aporta |
|---|---|---|
| Contexto | [`CLAUDE.md`](../../CLAUDE.md), `services/backend/CLAUDE.md`, `apps/*/CLAUDE.md`, [ADRs](../02-adr/README.md), [glosario](../01-problem/glossary.md) | Reglas de arquitectura, datos, resiliencia, seguridad, LLM e IaC; decisiones que no se rediscuten |
| Skills de OpenSpec | [`.claude/skills/`](../../.claude/skills/) (enlazadas a `.agents/skills/`) y [`openspec/config.yaml`](../../openspec/config.yaml) | Proponer, implementar y archivar cada change; reglas por artefacto y acciones del `lifecycle` que el agente sigue sin preguntar (modo `auto`); OpenSpec no ejecuta nada por sí mismo |
| Comandos | [`.claude/commands/`](../../.claude/commands/) | Revisar (`/review`) y registrar hallazgos (`/audit-entry`) |
| Hooks | [`.claude/hooks/`](../../.claude/hooks/), [`.claude/settings.json`](../../.claude/settings.json) | Bloquean ediciones a `.env`, claves, lockfiles y migraciones existentes; formatean y pasan el linter tras cada edición; permisos mínimos (sin `git push`, sin leer secretos) |
| Subagentes | [`.claude/agents/`](../../.claude/agents/) | Revisión especializada con contexto limpio: no comparten el "sesgo" del agente que escribió el código |
| Harness | Workflows de CI, `Makefile`, `import-linter`, pre-commit | Verificación determinista e independiente de la IA |
| Memoria del proceso | [`docs/ai-audit/LOG.md`](../ai-audit/LOG.md) | Evidencia de auditoría y origen de nuevas reglas |

## 3. Ciclo por funcionalidad

| Paso | Quién | Cómo |
|---|---|---|
| 1. Proponer | IA propone, persona aprueba | `/openspec-propose <nombre>`: proposal (por qué, alcance, requisitos y ADRs), design, specs con escenarios y tasks < 300 líneas con su prueba; **sin código**. `openspec validate <nombre> --strict` |
| 2. Implementar | IA | `/openspec-apply-change`: una tarea a la vez; prueba primero; los hooks formatean y pasan el linter en cada edición |
| 3. Verificar | Harness | Acción `verify-change` del `lifecycle`: `make check` (o el del componente), que incluye `openspec validate --all --strict` y `openspec doctor`, con la salida visible |
| 4. Revisar | Subagentes + persona | `/review`: tabla consolidada de hallazgos por severidad, con el control de SECURITY.md o el ADR que se viola; el resultado queda en `openspec/changes/<nombre>/review.md`, que `confirm-review` exige antes de archivar |
| 5. Corregir | IA, con aprobación | Refactor de los hallazgos bloqueantes y mayores |
| 6. Registrar | IA redacta, persona aprueba | `/audit-entry` si el hallazgo revela un patrón de error de la IA → nueva regla en `CLAUDE.md` |
| 7. Archivar | IA, con aprobación | `/openspec-archive-change` (antes confirma que `/review` no dejó hallazgos abiertos): las specs del change pasan a `openspec/specs/` y el change se mueve a `openspec/changes/archive/` |
| 8. Commit | Persona aprueba | **Un solo commit** con el código, el change archivado y las specs, que referencia los requisitos (`RF-xx`) |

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
