---
description: Revisar el cambio actual con los subagentes y el harness antes del commit
---
Revisa el cambio actual antes del commit.

1. Ejecuta `git status` y `git diff HEAD --stat` para saber qué se tocó.
2. Ejecuta las verificaciones de los componentes tocados y muestra su salida:
   - siempre → `make spec-check` (OpenSpec; ya incluido si se ejecuta `make check`)
   - backend → `make check`
   - dashboard → `make dashboard-test`
   - móvil → `make mobile-test`
   - `infra/terraform` → `make iac-check`
3. Invoca los subagentes que correspondan:
   - **Siempre:** `architecture-guardian`.
   - Si se tocó `ingestion`, `processor`, `fleet_api`, `agent`, migraciones, `infra/`, `tools/load` o el `SyncEngine` móvil → `streaming-resilience-reviewer`.
   - Si se tocaron interfaces HTTP, el agente, Docker, compose, `infra/terraform` o dependencias → `security-reviewer`.
4. Consolida todos los hallazgos en una sola tabla ordenada por severidad, sin duplicados.
5. Para cada hallazgo **bloqueante o mayor** propone el refactor, pero no lo apliques hasta que yo lo apruebe.
6. Si un hallazgo revela un error típico de la IA, sugiere ejecutar `/audit-entry`.
7. Si el cambio pertenece a un change de OpenSpec, guarda el resultado en `openspec/changes/<nombre>/review.md`: fecha, archivos revisados, salida resumida de las verificaciones, la tabla consolidada con el estado de cada hallazgo (abierto, resuelto o justificado) y un veredicto final ("sin hallazgos bloqueantes ni mayores abiertos" o la lista de lo que falta). Actualízalo cada vez que se resuelva un hallazgo.
