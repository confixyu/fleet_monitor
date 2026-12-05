# fleet-simulation Specification

## Purpose

Simular una flota de cientos de vehículos que envía telemetría igual que la app móvil, para alimentar el sistema en local y comprobar su latencia de ingesta y que los datos llegan completos.

## Requirements

### Requirement: Simulación de vehículos
El simulador SHALL hacer que cada usuario virtual actúe como un vehículo semilla. Cada uno se mueve por la ciudad y envía lotes con el token de su propio dispositivo, con puntos que cumplen `telemetry-batch.v1` y `event_id` UUIDv7 únicos. El número de vehículos, el intervalo y la duración MUST ser configurables.

#### Scenario: Ejecución básica
- **WHEN** se ejecuta `make load` con la configuración por defecto
- **THEN** se envían lotes de cientos de vehículos distintos y la ingesta los acepta con `202`

#### Scenario: Cada vehículo usa su propio token
- **WHEN** el simulador envía un lote de un vehículo
- **THEN** usa el token del dispositivo asociado a ese vehículo y nunca el de otro

### Requirement: Vehículos detenidos en zona crítica
Una fracción configurable de los vehículos (`STOPPED_SHARE`, 10 % por defecto) SHALL detenerse dentro de una zona crítica semilla, con velocidad menor de 1 km/h y desplazamientos menores de 10 m.

#### Scenario: Vehículos detenidos en zona crítica (manual)
- **WHEN** se ejecuta `make load` con `STOPPED_SHARE` en 10 % y una duración mayor de 2 minutos con `STOP_ALERT_MINUTES` en 2, y después se consultan los vehículos detenidos y las alertas
- **THEN** alrededor del 10 % de los vehículos está `stopped` en una zona crítica y cada uno tiene una sola alerta

### Requirement: Umbral de latencia de ingesta
El simulador SHALL fallar si el p95 de la latencia de ingesta por lote supera 300 ms o si más del 1 % de las peticiones válidas falla (RNF-03).

#### Scenario: Umbral superado
- **WHEN** el p95 de la latencia supera 300 ms durante la ejecución
- **THEN** k6 termina con un código de salida distinto de 0

### Requirement: Llegada completa de los datos
Tras una ejecución SHALL poder comprobarse que el histórico contiene exactamente los puntos únicos aceptados, sin duplicados (RF-04).

#### Scenario: Verificación tras la carga, paso a paso (manual)
- **WHEN** con el sistema levantado se ejecuta `make load` y, al terminar, se compara la consulta de conteo documentada sobre el histórico con el número de puntos aceptados que reporta el resumen de k6
- **THEN** ambos números coinciden y no hay pares `(vehicle_id, recorded_at)` repetidos
