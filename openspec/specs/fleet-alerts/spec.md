# fleet-alerts Specification

## Purpose

Avisar al operador, una sola vez y sin falsas alarmas, cuando un vehículo pasa demasiado tiempo detenido dentro de una zona crítica.

## Requirements

### Requirement: Alerta de detención prolongada en zona crítica
El sistema SHALL generar una alerta `PROLONGED_STOP_IN_CRITICAL_ZONE`, de severidad `critical`, cuando se cumplen a la vez estas condiciones: el vehículo está `stopped` con una detención abierta, su zona actual es `critical` y la detención alcanza `STOP_ALERT_MINUTES` (20 por defecto) medidos en hora del evento (RF-08).

#### Scenario: Detención de 21 minutos en zona crítica
- **WHEN** el vehículo "ABC123" está detenido dentro de la zona crítica "Puerto Norte" desde hace 21 minutos (hora del evento) y llega un punto en vivo
- **THEN** se genera una alerta `PROLONGED_STOP_IN_CRITICAL_ZONE` para esa detención

#### Scenario: En el minuto exacto
- **WHEN** la detención alcanza exactamente `STOP_ALERT_MINUTES`
- **THEN** se genera la alerta

#### Scenario: Zona no crítica
- **WHEN** un vehículo lleva 30 minutos detenido en una zona `depot`
- **THEN** no se genera ninguna alerta

### Requirement: Una sola alerta por detención
Cada detención SHALL generar como máximo una alerta, aunque se evalúe muchas veces, se reprocese el lote o el barrido la evalúe a la vez (invariante I3). La base de datos lo respalda como defensa en profundidad.

#### Scenario: Evaluaciones repetidas
- **WHEN** una detención ya alertada recibe más puntos y pasa por varios barridos
- **THEN** sigue habiendo una sola alerta para esa detención

#### Scenario: Reproceso del lote
- **WHEN** el lote que generó una alerta se vuelve a procesar tras un reinicio
- **THEN** no se crea una segunda alerta

### Requirement: Sin alertas por datos pasados
Las alertas SHALL generarse solo a partir de puntos en vivo, o desde el barrido para vehículos con una recepción reciente. Un punto tardío o diferido MUST NOT generar alertas (RF-09, invariante I4).

#### Scenario: Detención pasada sincronizada tarde
- **WHEN** un vehículo que estuvo 40 minutos detenido en una zona crítica sin red sincroniza esos puntos al reconectar
- **THEN** no se genera una alerta en vivo por esa detención pasada

### Requirement: Alerta para vehículos que dejan de enviar
El barrido SHALL evaluar la política de alertas para los vehículos detenidos que reducen o pausan su envío. Usa la hora actual como referencia, siempre que su última recepción sea más reciente que `OFFLINE_AFTER_MINUTES`.

#### Scenario: Teléfono que deja de enviar estando detenido
- **WHEN** un vehículo detenido en zona crítica envía su último punto a los 18 minutos de detención y su última recepción tiene menos de 5 minutos al cumplirse los 20
- **THEN** el barrido genera la alerta sin esperar un punto nuevo

### Requirement: Mensaje generado por el servidor
El texto de la alerta SHALL construirse en el servidor a partir de datos estructurados (placa, zona y duración), con un máximo de 300 caracteres. MUST NOT incluir texto libre proveniente del dispositivo.

#### Scenario: Mensaje de la alerta
- **WHEN** se genera una alerta para "ABC123" en "Puerto Norte"
- **THEN** el mensaje contiene la placa, el nombre de la zona y los minutos de detención, y no contiene datos enviados por el dispositivo
