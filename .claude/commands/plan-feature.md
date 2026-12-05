---
description: Planear una funcionalidad antes de escribir código
argument-hint: <historia o bloque del plan>
---
Vamos a planear: $ARGUMENTS

**No escribas código en este paso.**

1. Lee `CLAUDE.md`, `docs/PLAN.md` (sección "Plan ajustado a 12 horas" y la sección relacionada), los ADRs relevantes y el glosario.
2. Si algo es ambiguo, hazme como máximo 3 preguntas, ordenadas por impacto, y espera.
3. Entrega:
   - **Criterios de aceptación** (Gherkin breve).
   - **Archivos** a crear o modificar, por capa.
   - **Tareas** de menos de 300 líneas cada una, en orden, cada una con su prueba (qué prueba falla primero).
   - **Riesgos** (datos, resiliencia, seguridad) y casos borde a probar.
   - **Subagentes** que deben revisar el resultado.
   - **Fuera de alcance** explícito.
4. Espera mi aprobación antes de implementar.
