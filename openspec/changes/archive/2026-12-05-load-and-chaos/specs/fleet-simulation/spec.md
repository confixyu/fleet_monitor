# Spec Delta

## ADDED Requirements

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
