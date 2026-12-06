# Review

Una sola ronda de `/review`: se corrigen los hallazgos bloqueantes y mayores, y los menores quedan como deuda.

## Revisores

| Revisor | Modelo | Resultado |
|---|---|---|
| `architecture-guardian` | Opus | 2 mayores, 6 menores |
| `security-reviewer` | Sonnet | 1 mayor (evidencia), 6 menores |
| `streaming-resilience-reviewer` | Sonnet | 2 mayores, 6 menores |

**Lo que confirmaron sin hallazgos:**
- **Capas y DI:** 5 contratos de `import-linter`; `domain` puro; herramientas sin LangChain; dependencias solo en `bootstrap`; puertos de 3 métodos o menos.
- **Sesión:** cookie verificada con la clave pública y reenviada como `Bearer`; el token de dispositivo se rechaza; `Origin` exacto.
- **Controles A1, A3 y A4** con sus pruebas, y `<tool_data>` con `<` escapado.
- **Resiliencia:** con el breaker del LLM abierto, `assistant_unavailable` sin I/O; timeouts en todas las llamadas de red; `max_retries=0` en los SDK.
- **Contenedores:** la clave del LLM solo en `agent`, que no publica puertos.

## Hallazgos mayores (sin bloqueantes)

| # | Origen | Problema | Estado |
|---|---|---|---|
| OA1 | Resiliencia y arquitectura | El chat no cancelaba la petición al desmontar o cerrar sesión: el agente seguía gastando LLM por respuestas que nadie leía | Resuelto: `AbortController` por pregunta, `reader.cancel()` en `finally` y `AbortError` silencioso |
| OA2 | Resiliencia | Al desconectarse el cliente, los generadores internos (runtime y `astream`) no se cerraban de inmediato | Resuelto: `aclosing` en el caso de uso y en `LangGraphRuntime`; además, un éxito tardío ya no cierra un breaker que se abrió mientras tanto |
| OA3 | Arquitectura y resiliencia | Un flujo cortado sin `done` ni `error` dejaba la respuesta a medias sin aviso | Resuelto: `stream_interrupted` con mensaje en español |
| OA4 | Arquitectura | `agent-design.md` describía una memoria de 10 turnos inexistente | Resuelto: documento corregido; `conversation_id` documentado como solo devuelto |
| OA5 | Seguridad (evidencia) | A2 pide una eval de inyección indirecta con el modelo real | Resuelto: eval con una zona maliciosa y el modelo real; el agente no obedeció (ver `verification.md`) |

**También, a raíz de la revisión:** la rama "servicio no disponible" de `App` quedó especificada en `specs/operator-dashboard`.

**AUD-011:** los informes declaran por tarea qué pruebas se vieron fallar por aserción y cuáles se demostraron revirtiendo la línea clave:
- **Por aserción:** 29 de la API del chat, 20 de `HttpFleetQuery` y 16 del runtime.
- **Revirtiendo la línea clave:** los límites de las herramientas y los logs de A4.
- **Excepciones declaradas:**
  - las pruebas de configuración y del limitador se escribieron después del código;
  - las de `ChatPanel` fallaron primero por elemento ausente;
  - el chat del rediseño falló por import antes de implementarse.

## Deuda (menores)

| # | Problema |
|---|---|
| D1 | Un paso del modelo puede pedir varias herramientas en serie; solo las acota el plazo de 30 s |
| D2 | Los nombres de zona y las placas no se truncan antes de ir al LLM |
| D3 | El evento `tool_call` envía al navegador los argumentos generados (inocuo; el dashboard solo muestra el nombre) |
| D4 | El límite de preguntas es por proceso y se reinicia con el servicio |
| D5 | `agent_tool_timeout_s` y el presupuesto HTTP son iguales (5 s); `llm_timeout_s` < `agent_deadline_s` no se valida en la configuración |
| D6 | Un `429` por cuota agotada cuenta como transitorio y abre el breaker |
| D7 | Frases en español ("datos no disponibles") dentro del código, sin constante única |
| D8 | `AgentDependencies.answer` tipado con la clase concreta; `VehicleStatus.status` y `ActiveAlert.severity` como `str` |
| D9 | Con el breaker de `fleet-api` abierto, la pregunta sigue pasando por dos llamadas al LLM (la spec solo exige < 1 s para el breaker del LLM) |

## Veredicto

**Sin hallazgos bloqueantes ni mayores abiertos.** Queda la deuda D1–D9.
