# ADR-008: Usar Claude como LLM principal sin depender del proveedor

- **Estado:** Aceptado; el proveedor principal lo reemplaza [ADR-019](ADR-019-openai-como-proveedor-llm-principal.md) (OpenAI). Las reglas de diseño siguen vigentes.
- **Fecha:** 2026-12-05
- **Relacionado con:** ADR-007 (LangGraph)

## Contexto

El agente operativo necesita un LLM con buen *tool calling*. Se elige **Claude** como proveedor principal, con un requisito explícito: **el sistema no debe depender de un proveedor.**

Riesgos de acoplarse a un proveedor: cambios de precio, caídas, límites de tasa, cambios en políticas de datos, retiro de modelos y regulación.

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| SDK del proveedor directo en todo el código | Simple; acceso a todas las funciones | Acoplamiento total: cambiar de proveedor implica reescribir |
| **Interfaz de modelos de LangChain (ya viene con LangGraph) + fábrica propia por configuración** | Sin componentes extra. Cambiar de proveedor es cuestión de configuración | Mínimo común denominador entre proveedores |
| Gateway de LLM (proxy unificado tipo LiteLLM) | Centraliza claves, costos y *fallbacks* | Un componente más que operar en un MVP |

## Decisión

**Claude como proveedor principal, accedido solo a través de la interfaz neutral de modelos y de una fábrica configurable.** Un gateway de LLM queda como evolución si aparecen más consumidores de LLM.

### Reglas de diseño

1. **Un solo punto de contacto con el proveedor:** solo `infrastructure/llm/` importa paquetes específicos (`langchain_anthropic`, `anthropic`, etc.). Se verifica con `import-linter`.
2. **Modelo por configuración, nunca en el código:**
   ```dotenv
   LLM_PROVIDER=anthropic
   LLM_MODEL=claude-sonnet-5-5        # verificar IDs vigentes en la documentación del proveedor
   LLM_FALLBACK_PROVIDER=             # segundo proveedor en la nube; vacío = respuesta degradada
   LLM_FALLBACK_MODEL=
   LLM_TIMEOUT_S=20
   LLM_MAX_OUTPUT_TOKENS=1024
   ```
3. **Prompts neutrales y versionados** en archivos (`prompts/system.v1.md`). Las funciones exclusivas de un proveedor (por ejemplo, el *prompt caching* de Anthropic) se activan solo como opción del adaptador; **el sistema debe funcionar sin ellas**.
4. **Herramientas con esquema neutral** (ADR-007): el adaptador las traduce al formato de cada proveedor.
5. **Resiliencia:** un circuit breaker por proveedor. Si la llamada al principal falla o su circuito está abierto, se usa el *fallback* configurado o una respuesta degradada ("el asistente no está disponible; el mapa y las alertas siguen funcionando").
6. **La portabilidad se demuestra, no se promete:** las evals (conjunto de preguntas de referencia) se ejecutan contra Claude **y al menos un modelo alternativo**, y se reporta la tasa de acierto de cada uno.
   - En cada PR: evals con un **LLM falso con guion** (prueban el grafo, las herramientas y el manejo de errores, sin costo).
   - A demanda o cada noche: evals con modelos reales.
7. **Observabilidad neutral:** métricas de tokens, latencia, costo estimado y errores etiquetadas por `provider` y `model`.
8. **Datos mínimos:** al LLM solo se le envía lo necesario (placas, estados, zonas). Nada de datos personales del conductor que no sean imprescindibles.

### Elección de modelo dentro de Claude

- **Agente en la demo:** un modelo de gama media (equilibrio entre calidad de *tool calling*, latencia y costo).
- **Iteración local y evals frecuentes:** el modelo más económico.
- Los IDs exactos se configuran con las variables `LLM_*` (`.env.example`).

## Consecuencias

- ✅ Cambiar de proveedor = cambiar configuración + ejecutar evals.
- ✅ Una caída del proveedor no tumba el sistema: solo degrada el chat.
- ⚠️ Mínimo común denominador: algunas funciones de Claude no se usan en el núcleo.
- ⚠️ Un prompt afinado para un modelo puede rendir peor en otro: las evals lo detectan. Solo si una eval lo demuestra se permiten variantes por proveedor (`prompts/<proveedor>/`).
- 📝 **Alcance:** el 2026-12-05 el *fallback* pasó a Could (`requirements.md` §5): el MVP usa solo el proveedor principal con su circuit breaker y una respuesta degradada. El diseño de abajo queda para cuando se implemente.
- 📝 ***Fallback*:** un segundo proveedor en la nube, configurado con `LLM_FALLBACK_*` y con su propio circuit breaker. Se usa cuando la llamada al principal falla (timeout o error tras su reintento) o cuando su breaker está abierto, dentro del límite de 30 s por pregunta; nunca a mitad de una respuesta ya iniciada. Si ambos fallan, respuesta degradada. Su clave, como la del principal, solo existe en `agent`. Elegir el proveedor implica añadir su paquete de integración en `infrastructure/llm/`, que requiere aprobación (nombre y versión).
- 📝 **Regla para la IA:** "Ningún ID de modelo ni import de SDK de proveedor fuera de `infrastructure/llm/`. Todo parámetro del LLM sale de la configuración."
