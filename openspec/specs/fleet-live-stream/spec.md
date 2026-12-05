# fleet-live-stream Specification

## Purpose

Empujar al dashboard los cambios de la flota y las alertas en tiempo real, sin saturar el navegador aunque cambien miles de vehículos por segundo.

## Requirements

### Requirement: Flujo SSE autenticado
`GET /v1/stream` SHALL exigir la cookie de sesión (`401` sin ella) y responder `text/event-stream` con `Cache-Control: no-store`. Al conectar o reconectar envía un evento `snapshot` con los vehículos y las alertas abiertas (RF-21).

#### Scenario: Conexión inicial
- **WHEN** un operador autenticado abre `/v1/stream`
- **THEN** el primer evento es `snapshot` con el estado actual de los vehículos y las alertas abiertas

#### Scenario: Abuso sin sesión
- **WHEN** se abre `/v1/stream` sin cookie
- **THEN** la respuesta es `401`

### Requirement: Cambios agregados por segundo
Los cambios de estado de los vehículos SHALL enviarse como un evento `vehicles.updated` como máximo una vez por segundo por conexión, con solo los vehículos que cambiaron y su último estado. Un cambio recibido más de una vez (mismo `event_id`) MUST aplicarse una sola vez (RF-21, RNF-02).

#### Scenario: Muchos cambios en un segundo
- **WHEN** llegan 500 cambios de 100 vehículos en el mismo segundo
- **THEN** cada conexión recibe un solo `vehicles.updated` con 100 vehículos, cada uno en su último estado

#### Scenario: Evento duplicado
- **WHEN** el mismo `vehicle.state-changed.v1` llega dos veces
- **THEN** se aplica una sola vez

### Requirement: Alertas inmediatas
Cada alerta nueva SHALL enviarse de inmediato como evento `alert.created`, con `id` igual al `alert_id`, y una alerta duplicada MUST enviarse una sola vez (RF-22).

#### Scenario: Alerta nueva
- **WHEN** se publica una alerta en `alerts.v1`
- **THEN** cada operador conectado recibe `alert.created` en menos de 3 segundos, con su `id`

### Requirement: Latido
El flujo SHALL enviar un `heartbeat` cada 15 s para que el cliente detecte una conexión caída.

#### Scenario: Sin cambios
- **WHEN** no hay cambios durante 30 s
- **THEN** el cliente recibe al menos dos `heartbeat`
