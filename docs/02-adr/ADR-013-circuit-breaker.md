# ADR-013: Circuit breaker propio, pequeño y probado, en `fleet.shared`

- **Estado:** Aceptado
- **Fecha:** 2026-12-05
- **Relacionado con:** [resilience.md](../03-architecture/resilience.md), ADR-008 (LLM)

## Contexto

Los requisitos exigen circuit breakers en la comunicación entre microservicios. Las llamadas protegidas son `agent → fleet-api` y `agent → LLM`, ambas **async** (`httpx`, SDK del LLM). Necesitamos además exponer el estado del breaker en logs y métricas, y probarlo con un reloj controlado.

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| Librería existente (`pybreaker`, `aiobreaker`, `purgatory`) | No se escribe código | Soporte async y mantenimiento variables; integrar métricas y un reloj falso puede requerir adaptadores igualmente |
| **Implementación propia (~100 líneas) detrás de un puerto** | Async nativo, reloj inyectable, métricas y logs a medida, cero dependencias; la máquina de estados queda explícita y auditable | Hay que probarla bien |
| Service mesh (Envoy/Istio) | Resiliencia fuera del código | Desproporcionado para el MVP local |

## Decisión

**Implementación propia en `fleet.shared.resilience`**, con la máquina de estados clásica (cerrado → abierto → semiabierto) y pruebas exhaustivas.

| Parámetro | Valor por defecto | Configurable por dependencia |
|---|---|---|
| Umbral de apertura | 5 fallos consecutivos | Sí |
| Tiempo en abierto | 30 s | Sí |
| Llamadas de prueba en semiabierto | 1 | Sí |
| Qué cuenta como fallo | Timeout, error de conexión, `5xx`, `429` | Sí (los `4xx` del cliente no abren el circuito) |

- Con el circuito abierto, la llamada falla **de inmediato** con `CircuitOpenError`; el caso de uso decide la degradación (ver [resilience.md](../03-architecture/resilience.md)).
- Cada transición de estado genera un log estructurado y una métrica (`circuit_breaker_state{dependency=...}`).
- Se combina siempre con timeout explícito y con reintentos limitados **por fuera** del breaker (nunca se reintenta con el circuito abierto).

## Consecuencias

- ✅ Comportamiento determinista y probado (reloj falso: abrir, esperar, semiabrir, cerrar).
- ✅ Sin dependencia de terceros en una pieza crítica de resiliencia.
- ⚠️ Código propio que mantener: se limita al mínimo y se cubre con pruebas.
- 📝 Además, en la nube ECS usa su propio *deployment circuit breaker* (Terraform) para revertir despliegues fallidos: es otro nivel del mismo patrón.
