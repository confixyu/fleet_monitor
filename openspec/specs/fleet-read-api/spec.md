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

### Requirement: Vehículos detenidos
`GET /v1/vehicles/stopped` SHALL devolver, para un operador autenticado, los vehículos con `status=stopped` cuyo `stopped_since` sea anterior a `min_minutes` minutos, con `stopped_for_minutes` y su zona, filtrados opcionalmente por `zone_type`. `min_minutes` es obligatorio (1–1440) y `zone_type` MUST ser `critical`, `restricted` o `depot`; fuera de eso, `422` (RF-23).

#### Scenario: Detenidos en zonas críticas
- **WHEN** hay vehículos detenidos 25 y 10 minutos en una zona crítica y se consulta `/v1/vehicles/stopped?min_minutes=20&zone_type=critical`
- **THEN** solo aparece el de 25 minutos, con `stopped_for_minutes` y la zona

#### Scenario: Argumento inválido
- **WHEN** se consulta con `min_minutes=0` o `zone_type=lobby`
- **THEN** la respuesta es `422` sin llegar a la consulta SQL

### Requirement: Filtros de vehículos y alertas
`GET /v1/vehicles` SHALL aceptar `plate` (búsqueda exacta, `^[A-Z0-9-]{3,10}$`) y `GET /v1/alerts` SHALL aceptar `severity` (`critical`, `warning` o `info`). Un valor fuera de formato MUST responder `422` (RF-23).

#### Scenario: Búsqueda por placa
- **WHEN** se consulta `/v1/vehicles?plate=SIM-0001`
- **THEN** la respuesta contiene solo ese vehículo, o una lista vacía si no existe

### Requirement: Sesión por cabecera para el agente
`fleet-api` SHALL aceptar la sesión del operador también como `Authorization: Bearer <token>`, con las mismas verificaciones que la cookie (EdDSA, `aud`, `iss`, `exp`). Un token de dispositivo MUST seguir siendo rechazado (control B1).

#### Scenario: Agente con la sesión del operador
- **WHEN** el agente llama a `/v1/vehicles/stopped` con `Authorization: Bearer` y la sesión del operador
- **THEN** la respuesta es `200`

#### Scenario: Abuso con token de dispositivo por cabecera
- **WHEN** se usa un token de dispositivo como `Bearer`
- **THEN** la respuesta es `401`
