# Review

Una sola ronda con `security-reviewer` (Sonnet): sin hallazgos bloqueantes ni mayores.

**Confirmado:**
- **Redes:** `ingestion` solo en `ingest` y `edge`; `fleet-api` en `backend` y `app`, sin puerto; `db`, `kafka`, `processor` y `fleet-api` no comparten red con `edge`; `app`, `ingest` y `backend` son internas; la clave del LLM sigue solo en `agent` (I3).
- **Límite de herramientas:** cada llamada sobrante recibe su `ToolMessage` de error y no se ejecuta (A3).
- **Truncado:** ocurre antes de `json.dumps`, y el escape de `<` en `<tool_data>` sigue aplicándose a la salida completa (A2).
- **Plazos:** el validador de `llm_timeout_s < agent_deadline_s` protege un plazo que el runtime aplica de verdad.

**Proceso:** la verificación de la tarea 2.1 encontró un error del diseño: `fleet-api` solo salía de `edge`, pero seguía compartiendo `backend` con `ingestion`. Se corrigió con la red `ingest` (ver `verification.md`).

**También en este commit, solo herramientas:** `make iac-check` usa la imagen oficial de `tflint` (v0.66.0, código en solo lectura) cuando no está instalado; ya no está en Homebrew. Resultado local: `tflint` sin problemas y `checkov` con 224 comprobaciones superadas, 0 fallidas y 17 omitidas.

## Deuda (menores)

| # | Problema |
|---|---|
| D1 | `agent_max_steps`, `agent_max_tools_per_step`, `agent_deadline_s` y `agent_tool_timeout_s` sin cota inferior (`gt=0`); solo los controla quien despliega |
| D2 | El truncado solo cubre `plate` y `name`; un campo de texto nuevo en una herramienta tendría que añadirse |
| D3 | `agent` e `ingestion` comparten `edge`; ambos exigen JWT |
| D4 | El aislamiento de redes no tiene prueba automática (solo la verificación manual registrada) |

## Veredicto

**Sin hallazgos bloqueantes ni mayores abiertos.** Queda la deuda D1–D4.
