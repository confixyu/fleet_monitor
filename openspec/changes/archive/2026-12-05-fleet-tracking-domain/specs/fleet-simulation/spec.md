# Spec Delta

## MODIFIED Requirements

### Requirement: Simulación de vehículos
El simulador SHALL hacer que cada usuario virtual actúe como un vehículo semilla. Cada uno se mueve por la ciudad y envía lotes con el token de su propio dispositivo, con puntos que cumplen `telemetry-batch.v1` y `event_id` UUIDv7 únicos. Una fracción configurable de los vehículos (`STOPPED_SHARE`, 10 % por defecto) SHALL detenerse dentro de una zona crítica semilla, con velocidad menor de 1 km/h y desplazamientos menores de 10 m. El número de vehículos, el intervalo, la duración y la fracción detenida MUST ser configurables.

#### Scenario: Ejecución básica
- **WHEN** se ejecuta `make load` con la configuración por defecto
- **THEN** se envían lotes de cientos de vehículos distintos y la ingesta los acepta con `202`

#### Scenario: Cada vehículo usa su propio token
- **WHEN** el simulador envía un lote de un vehículo
- **THEN** usa el token del dispositivo asociado a ese vehículo y nunca el de otro

#### Scenario: Vehículos detenidos en zona crítica (manual)
- **WHEN** se ejecuta `make load` con `STOPPED_SHARE` en 10 % y una duración mayor de 2 minutos con `STOP_ALERT_MINUTES` en 2, y después se consultan los vehículos detenidos y las alertas
- **THEN** alrededor del 10 % de los vehículos está `stopped` en una zona crítica y cada uno tiene una sola alerta
