# fleet-read-api Specification

## Purpose

Ofrecer a los operadores autenticados una consulta del estado actual de la flota y de las alertas abiertas, leída del modelo de lectura y nunca de la hypertable.

## Requirements

### Requirement: Estado actual de los vehículos
`GET /v1/vehicles` SHALL devolver, para un operador autenticado, la lista de vehículos con `vehicle_id`, `plate`, `status`, `lat`, `lon`, `speed_kmh`, `last_seen_at`, `stopped_since` y `zone` (o `null`), leídos del estado actual (RF-23).

#### Scenario: Vehículos de la flota
- **WHEN** un operador autenticado consulta `/v1/vehicles`
- **THEN** recibe un elemento por vehículo con estado, con su posición y su zona

#### Scenario: Abuso sin sesión
- **WHEN** se consulta `/v1/vehicles` sin cookie
- **THEN** la respuesta es `401`

### Requirement: Alertas abiertas
`GET /v1/alerts` SHALL devolver las alertas abiertas, más recientes primero, con un `limit` de 1 a 200 (por defecto 100). Un parámetro fuera de rango MUST responder `422` sin llegar a la consulta SQL (RF-23).

#### Scenario: Alertas abiertas
- **WHEN** hay alertas abiertas y un operador consulta `/v1/alerts`
- **THEN** las recibe ordenadas de la más reciente a la más antigua, con placa, zona y mensaje

#### Scenario: Límite fuera de rango
- **WHEN** se consulta `/v1/alerts?limit=1000`
- **THEN** la respuesta es `422`

### Requirement: Respuestas seguras
Las respuestas de `fleet-api` SHALL llevar `Cache-Control: no-store`, `X-Content-Type-Options: nosniff` y `Referrer-Policy: no-referrer`, y sus errores MUST ser `problem+json` sin trazas internas. Los logs MUST NOT registrar coordenadas, cookies ni tokens (controles B5, B6 y D5).

#### Scenario: Error interno
- **WHEN** una consulta provoca una excepción no controlada
- **THEN** la respuesta es `500` con un cuerpo genérico y un `request_id`, sin traceback
