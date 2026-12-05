# vehicle-tracking Specification

## Purpose

Mantener el estado actual de cada vehículo (en movimiento, detenido o sin señal), su zona y sus detenciones, a partir de la telemetría y de forma coherente con la hora del evento, aunque los datos lleguen tarde, desordenados o repetidos.

## Requirements

### Requirement: Estado actual monótono por hora del evento
El sistema SHALL mantener un estado actual por vehículo (`moving`, `stopped` u `offline`), con su última posición, `last_seen_at` (hora del evento) y `last_received_at` (hora de recepción). El estado MUST avanzar solo con puntos cuya hora del evento sea posterior a `last_seen_at`. Un punto con `recorded_at` ≤ `last_seen_at` se guarda en el histórico sin alterar el estado (RF-05, invariante I1).

#### Scenario: Dato tardío
- **WHEN** el estado de un vehículo tiene `last_seen_at` a las 10:05 y llega un punto con `recorded_at` a las 10:00
- **THEN** el punto queda en el histórico, y la posición, el estado y `last_seen_at` del vehículo no cambian

#### Scenario: Puntos desordenados dentro de un lote
- **WHEN** un lote trae puntos del mismo vehículo a las 10:02, 10:00 y 10:01
- **THEN** se aplican en orden de `recorded_at` y el estado final corresponde al punto de las 10:02

#### Scenario: Mensaje repetido
- **WHEN** el mismo punto se procesa dos veces
- **THEN** el estado es el mismo que tras procesarlo una sola vez

### Requirement: Detención con histéresis
Un vehículo SHALL pasar a `stopped` solo cuando, desde un punto ancla, se mantiene a menos de `STOP_SPEED_KMH` (3 km/h) y a menos de `STOP_RADIUS_M` (30 m) durante más de `STOP_MIN_SECONDS` (60 s). Su `stopped_since` es la hora del evento del inicio. Sale de `stopped` al alcanzar `STOP_EXIT_SPEED_KMH` (5 km/h) o al alejarse más de `STOP_EXIT_RADIUS_M` (50 m) del ancla. Un punto con `accuracy_m` mayor de 100 MUST NOT mover el ancla (RF-07, invariante I5).

#### Scenario: Detención confirmada
- **WHEN** un vehículo envía puntos a 1 km/h dentro de un radio de 10 m durante 90 s
- **THEN** su estado es `stopped` con `stopped_since` igual a la hora del primer punto lento

#### Scenario: Parada breve
- **WHEN** un vehículo se mantiene lento solo 40 s y luego acelera
- **THEN** su estado nunca pasa a `stopped` y no se registra ninguna detención

#### Scenario: Ruido de GPS sin salida
- **WHEN** un vehículo detenido reporta un punto a 40 m del ancla con 4 km/h
- **THEN** sigue `stopped`, porque no superó ni 5 km/h ni 50 m

#### Scenario: Salida de la detención
- **WHEN** un vehículo detenido reporta un punto a 8 km/h
- **THEN** pasa a `moving` y su detención queda cerrada con la hora del evento de ese punto

#### Scenario: Precisión mala
- **WHEN** durante una detención candidata llega un punto con `accuracy_m` 150
- **THEN** el ancla no cambia

### Requirement: Una detención abierta como máximo
Cada detención SHALL registrarse con su inicio, su ubicación y su zona, y cerrarse al salir. Un vehículo MUST tener como máximo una detención abierta a la vez (invariante I2). La base de datos lo respalda como defensa en profundidad.

#### Scenario: Detención registrada
- **WHEN** un vehículo pasa a `stopped` y luego a `moving`
- **THEN** existe una detención con inicio y fin, y no queda ninguna abierta para ese vehículo

### Requirement: Zona actual
El sistema SHALL determinar en qué zona (`critical`, `restricted` o `depot`) está cada punto nuevo. Si cae en varias, prevalece la de mayor severidad (`critical` > `restricted` > `depot`). La zona actual del vehículo es la de su último punto (RF-06).

#### Scenario: Punto dentro de una zona crítica
- **WHEN** un vehículo reporta una posición dentro del polígono de una zona crítica
- **THEN** su zona actual es esa zona, con su nombre y su tipo

#### Scenario: Zonas solapadas
- **WHEN** un punto cae a la vez dentro de una zona `depot` y de una `critical`
- **THEN** su zona actual es la `critical`

#### Scenario: Fuera de toda zona
- **WHEN** un vehículo sale de todas las zonas
- **THEN** su zona actual queda vacía

### Requirement: Datos diferidos
Un punto nuevo (`recorded_at` > `last_seen_at`) cuya recepción llega más de `LIVE_THRESHOLD_S` (120 s) después de su hora del evento SHALL actualizar el estado y las detenciones, pero MUST clasificarse como diferido, no en vivo (RF-09, invariante I4).

#### Scenario: Sincronización tras 40 minutos sin red
- **WHEN** un vehículo que estuvo 40 minutos sin red sincroniza sus puntos al reconectar
- **THEN** todos quedan en el histórico, el estado refleja la posición más reciente y esos puntos se tratan como diferidos

### Requirement: Paso a sin señal
Periódicamente (`SWEEP_INTERVAL_S`, 30 s), el sistema SHALL marcar `offline` a todo vehículo cuya última **recepción** sea más antigua que `OFFLINE_AFTER_MINUTES` (5 min) y que no esté ya `offline`. Con varias instancias, solo una ejecuta cada barrido. Un punto nuevo posterior lo devuelve a `moving` o a `stopped` (RF-10).

#### Scenario: Vehículo sin datos
- **WHEN** un vehículo no envía nada durante 6 minutos según la hora del servidor
- **THEN** su estado pasa a `offline`

#### Scenario: Reloj del teléfono atrasado
- **WHEN** un dispositivo con el reloj 10 minutos atrasado envía puntos sin parar
- **THEN** no se marca `offline`, porque la decisión usa la hora de recepción

#### Scenario: Barrido con dos instancias
- **WHEN** dos instancias del procesador ejecutan el barrido a la vez
- **THEN** solo una lo aplica en ese ciclo

### Requirement: Actualización concurrente sin pérdidas
Las actualizaciones del estado de un vehículo que provienen del consumo de telemetría y del barrido SHALL serializarse por vehículo, de modo que ninguna sobrescriba a la otra con un estado anterior.

#### Scenario: Barrido y punto nuevo a la vez
- **WHEN** el barrido marca `offline` a un vehículo mientras llega un punto nuevo de ese vehículo
- **THEN** el estado final es coherente con el punto más reciente, y no hay una actualización perdida

### Requirement: Logs del dominio sin coordenadas
Los logs del seguimiento SHALL registrar los identificadores y los conteos (puntos aplicados, tardíos, cambios de estado y detenciones abiertas o cerradas), y MUST NOT incluir coordenadas (control D5).

#### Scenario: Lote con cambios de estado
- **WHEN** se procesa un lote que cambia el estado de varios vehículos
- **THEN** el log registra los conteos y los `vehicle_id`, sin `lat` ni `lon`
