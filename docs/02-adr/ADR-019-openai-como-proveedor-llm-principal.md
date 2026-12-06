# ADR-019: OpenAI como proveedor LLM principal

- **Estado:** Aceptado
- **Fecha:** 2026-12-05
- **Modifica:** ADR-008 (solo la elección del proveedor principal; sus reglas de diseño se mantienen)
- **Relacionado con:** ADR-007 (LangGraph)

## Contexto

ADR-008 eligió Claude como proveedor principal, con el requisito de no depender del proveedor: modelo por configuración, SDK aislado en `agent/infrastructure/llm/` e interfaz neutral de modelos de LangChain. Por decisión del responsable del proyecto, el agente usará la **API de OpenAI** como proveedor principal.

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| Mantener Claude como principal | Sin cambios | No sigue la decisión del responsable |
| **OpenAI como principal y Anthropic seleccionable por configuración** | Cumple la decisión; demuestra RNF-10 (cambio de proveedor solo por configuración) con dos adaptadores reales | Una dependencia más (`langchain-openai`) |
| Solo OpenAI, quitando Anthropic | Menos dependencias | Se pierde la demostración de portabilidad |

## Decisión

**OpenAI es el proveedor por defecto (`LLM_PROVIDER=openai`); Anthropic sigue disponible con `LLM_PROVIDER=anthropic`.** Todas las reglas de ADR-008 siguen vigentes:

1. **Un solo punto de contacto con el proveedor:** `langchain_openai` y `openai`, como `langchain_anthropic` y `anthropic`, solo se importan en `agent/infrastructure/llm/`. `import-linter` lo verifica.
2. **Modelo solo por configuración:** el ID de `LLM_MODEL` se toma de la documentación vigente de OpenAI y nunca aparece en el código.
3. **Una clave por proveedor y solo en `agent`:** `OPENAI_API_KEY` (o `ANTHROPIC_API_KEY` si se elige Anthropic).
4. **Mismo prompt, mismas herramientas y mismo circuit breaker**, cualquiera que sea el proveedor.

**Dependencia aprobada:** `langchain-openai` 1.8.7, que trae `openai` ≥ 2.45 y `tiktoken`. Es compatible con el `langchain-core` 1.9 instalado.

## Consecuencias

- ✅ Cambiar entre OpenAI y Anthropic = cambiar `LLM_PROVIDER`, `LLM_MODEL` y la clave correspondiente.
- ✅ La fábrica de modelos tiene dos ramas reales, cada una con su prueba.
- ⚠️ El prompt se afinó de forma neutral; si la eval dorada rinde distinto entre proveedores, se documenta y solo entonces se permiten variantes por proveedor (ADR-008).
- 📝 El *fallback* entre proveedores sigue en Could (`requirements.md` §5).
