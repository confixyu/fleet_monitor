# Glosario (lenguaje ubicuo)

> Estos términos se usan **exactamente así** en código, tablas, tópicos y documentación.

| Término | Definición | En código |
|---|---|---|
| Vehículo | Unidad de la flota, identificada por placa | `Vehicle` |
| Dispositivo | Teléfono con la app instalada, asociado a un vehículo | `Device` |
| Punto de telemetría | Lectura con posición, velocidad, rumbo, precisión y hora del dispositivo | `TelemetryPoint` |
| Lote | Conjunto de puntos enviados en una sola petición | `TelemetryBatch` |
| Estado actual | Última situación conocida de un vehículo: `moving`, `stopped` u `offline` | `VehicleState`, `VehicleStatus` |
| Detención | Período con velocidad < `STOP_SPEED_KMH` (3 km/h) y desplazamiento < `STOP_RADIUS_M` (30 m) durante más de 60 s | `Stop` |
| Sin señal | Vehículo sin puntos durante más de `OFFLINE_AFTER_MINUTES` (5 min) | `VehicleStatus.OFFLINE` |
| Zona / Geocerca | Polígono geográfico con un tipo: `critical`, `restricted` o `depot` | `Zone`, `ZoneType` |
| Zona crítica | Zona donde una detención prolongada genera alerta | `ZoneType.CRITICAL` |
| Alerta | Evento que requiere atención del operador | `Alert` |
| Detención prolongada en zona crítica | Detención dentro de una zona crítica que supera `STOP_ALERT_MINUTES` (20 min) | `AlertType.PROLONGED_STOP_IN_CRITICAL_ZONE` |
| Hora del evento | Cuándo ocurrió la lectura (reloj del dispositivo) | `recorded_at` |
| Hora de recepción | Cuándo llegó al servidor | `received_at` |
| Dato tardío | Punto cuya hora del evento es anterior al `last_seen_at` del vehículo | (se guarda en histórico; no altera el estado ni dispara alertas en vivo) |
