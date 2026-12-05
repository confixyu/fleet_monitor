---
description: Registrar un hallazgo del código generado por IA y convertirlo en regla
argument-hint: <descripción breve del hallazgo>
---
Registra en `docs/ai-audit/LOG.md` el hallazgo: $ARGUMENTS

1. Usa el formato de las entradas existentes y el siguiente número AUD-XXX.
2. Completa: qué generó la IA, el problema y su escenario de falla concreto, cómo se detectó (subagente, prueba, hook, revisión manual), el refactor aplicado (con archivos) y la lección.
3. Propón **una regla corta y verificable** para la sección "Lecciones aprendidas" de `CLAUDE.md`. Si se puede automatizar (lint, import-linter, prueba, hook), propón también cómo.
4. Muéstrame la entrada y la regla, y espera mi aprobación antes de escribir.
