# Spec Delta

## ADDED Requirements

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
