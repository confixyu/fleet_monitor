# ADR-006: Server-Sent Events para el tiempo real del dashboard

- **Estado:** Aceptado
- **Fecha:** 2026-12-05
- **Relacionado con:** ADR-017 (sesión en cookie)

## Contexto

El dashboard necesita recibir posiciones y alertas en vivo. El flujo es casi totalmente **servidor → cliente**; lo único que el cliente envía son preguntas al chat, que son peticiones independientes. Con miles de vehículos actualizándose cada 5 s, enviar cada actualización por separado saturaría el navegador.

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| **SSE** | HTTP normal (pasa proxies y balanceadores), reconexión automática con `Last-Event-ID`, la cookie de sesión viaja sola, simple de implementar y probar | Solo servidor → cliente; `EventSource` no permite cabeceras personalizadas |
| WebSockets | Bidireccional | Más complejo (protocolo propio, reconexión manual, autenticación en el handshake); no se necesita bidireccionalidad |
| Polling | Trivial | Latencia y carga innecesarias |

## Decisión

**SSE en `GET /v1/stream`** (servido por `fleet-api`), y SSE también para la respuesta en streaming del chat (`POST /v1/chat`, leída con `fetch` + `ReadableStream`).

| Aspecto | Diseño |
|---|---|
| Autenticación | Cookie de sesión `HttpOnly` (ADR-017); nunca token en la URL |
| Conexión inicial | El primer evento es `snapshot` con el estado actual de toda la flota |
| Actualizaciones | **Agregación (coalescing):** `fleet-api` guarda la última actualización de cada vehículo y emite un evento `vehicles.updated` por segundo con los cambios acumulados |
| Alertas | Evento `alert.created` inmediato (sin agregación), con `id` para `Last-Event-ID` |
| Vida de la conexión | `heartbeat` cada 15 s; el cliente muestra conectado, reconectando o caído |
| Reconexión | Automática del navegador; el servidor reenvía `snapshot` y las alertas posteriores a `Last-Event-ID` |
| Infraestructura | Sin buffering en el proxy (nginx `proxy_buffering off`); idle timeout del ALB de 300 s (Terraform) |

## Consecuencias

- ✅ El navegador recibe como máximo un lote por segundo, independientemente del tamaño de la flota.
- ✅ Autenticación por cookie sin exponer tokens.
- ⚠️ Cada instancia de `fleet-api` mantiene las conexiones de sus clientes y consume todos los eventos (grupo de consumidores propio por instancia). Suficiente para el MVP y para decenas de operadores.
