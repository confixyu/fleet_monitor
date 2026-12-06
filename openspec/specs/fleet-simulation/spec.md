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

### Requirement: Peticiones duplicadas
El simulador SHALL reenviar, en una fracción configurable de las iteraciones (`DUPLICATE_SHARE`, 10 % por defecto), el último lote válido del vehículo idéntico (mismos `event_id`, cuerpo e `Idempotency-Key`). Cada duplicado MUST responder `202` y no MUST sumar puntos al total de aceptados (RF-50).

#### Scenario: Duplicados aceptados sin efecto
- **WHEN** se ejecuta `make load` con `DUPLICATE_SHARE=0.1`
- **THEN** alrededor del 10 % de las peticiones son duplicados, todos responden `202` y `points_accepted` solo cuenta puntos únicos

### Requirement: Peticiones con errores
El simulador SHALL enviar, en una fracción configurable de las iteraciones (`ERROR_SHARE`, 5 % por defecto), una petición inválida de un catálogo: JSON roto, latitud fuera de rango, campo obligatorio ausente, fecha futura, más de 500 puntos, `vehicle_id` en el cuerpo, token con la firma alterada y sin token. Cada caso MUST recibir su `4xx` esperado y ninguna petición de la corrida MUST recibir `5xx` (RF-50, controles B1 y B2).

#### Scenario: Errores rechazados sin fallar el servicio
- **WHEN** se ejecuta `make load` con `ERROR_SHARE=0.05`
- **THEN** alrededor del 5 % de las peticiones son inválidas, todas reciben su `4xx` esperado y la corrida no registra ningún `5xx`

#### Scenario: Abuso con token alterado o vehículo en el cuerpo
- **WHEN** el simulador envía un lote con la firma del token alterada, o con `vehicle_id` en el cuerpo
- **THEN** la ingesta responde `401` o `422`, respectivamente, y ningún punto se registra

### Requirement: Verificación automática tras la carga
`make verify-load` SHALL comparar el resumen de la última corrida con la base de datos, usando el rol de solo lectura, y MUST fallar con un código de salida distinto de cero si las filas de la corrida no coinciden con los puntos únicos aceptados, si alguna detención tiene más de una alerta o si hubo respuestas `5xx` (RF-51, RNF-04).

#### Scenario: Corrida sin pérdidas ni duplicados
- **WHEN** tras `make load` con duplicados y errores el procesador termina y se ejecuta `make verify-load`
- **THEN** informa que las filas coinciden con `points_accepted`, que no hay detenciones con más de una alerta y que no hubo `5xx`, y termina con código 0
