# fleet-events Specification

## Purpose

Publicar en el bus de eventos cada cambio de estado de un vehículo y cada alerta, de forma fiable y ordenada por vehículo, para que otros contextos (tiempo real, agente) reaccionen sin leer las tablas del core.

## Requirements

### Requirement: Publicación de cambios de estado
Cada cambio en el estado actual de un vehículo (posición, estado o zona) SHALL publicarse en `vehicle.state-changed.v1` conforme al contrato `vehicle-state-changed.v1`, con clave `vehicle_id`. El evento incluye su `event_id`, la placa, el estado anterior y el nuevo, la posición, la zona y `occurred_at`.

#### Scenario: Paso a detenido
- **WHEN** un vehículo pasa de `moving` a `stopped`
- **THEN** se publica un evento con `status` `stopped`, `previous_status` `moving` y `stopped_since`, que valida contra el contrato

#### Scenario: Paso a sin señal
- **WHEN** el barrido marca `offline` a un vehículo
- **THEN** se publica un evento con `status` `offline`

### Requirement: Publicación de alertas
Cada alerta creada SHALL publicarse en `alerts.v1` conforme al contrato `alert.v1`, con clave `vehicle_id` y con el mismo `alert_id` que se guardó.

#### Scenario: Alerta publicada
- **WHEN** se genera una alerta `PROLONGED_STOP_IN_CRITICAL_ZONE`
- **THEN** se publica un mensaje en `alerts.v1` que valida contra el contrato y lleva el `alert_id` guardado

### Requirement: Entrega al menos una vez
Los eventos SHALL registrarse en la misma transacción que el cambio de estado o la alerta que los origina, y publicarse después. Un evento ya registrado MUST publicarse aunque el procesador se caiga antes de publicarlo, salvo que Kafka lo rechace de forma permanente (escenario «Evento en cuarentena»). Los consumidores pueden recibir duplicados y deduplican por `event_id` o `alert_id`.

#### Scenario: Caída entre guardar y publicar
- **WHEN** el procesador guarda el cambio de estado y la alerta y se detiene antes de publicarlos
- **THEN** al volver a arrancar publica esos eventos, con su `event_id` y su `alert_id` originales

#### Scenario: Kafka no disponible
- **WHEN** Kafka no acepta publicaciones durante un minuto
- **THEN** los eventos quedan pendientes y se publican al volver, sin perder ninguno

#### Scenario: Evento en cuarentena
- **WHEN** Kafka rechaza un evento de forma permanente (por ejemplo, un mensaje demasiado grande), de modo que reintentarlo fallaría siempre igual
- **THEN** el evento queda en cuarentena con el tipo de error (nunca el contenido) y sale de la cola de pendientes
- **AND** los eventos siguientes del mismo vehículo se publican en orden, sin ese evento: el hueco es conocido y queda registrado en un log de error
- **AND** `/health` responde `degraded` con `quarantined_outbox_rows` igual al número de eventos en cuarentena
- **AND** el evento sigue en la base de datos, sin purgarse, para que una persona lo revise a mano

#### Scenario: Tópico inexistente
- **WHEN** un tópico configurado no existe
- **THEN** el procesador no arranca si falta al iniciar; si desaparece en marcha, ningún evento se pone en cuarentena: la cola se bloquea, el ciclo del relay cuenta como fallido y `/health` lo informa en `failing_workers` cuando se repite

#### Scenario: Sin cambio de estado no hay evento
- **WHEN** se procesa un dato tardío que no altera el estado
- **THEN** no se registra ni se publica ningún evento

### Requirement: Orden por vehículo
Los eventos de un mismo vehículo SHALL publicarse en el orden en que se registraron.

#### Scenario: Dos cambios seguidos
- **WHEN** un vehículo pasa a `stopped` y luego a `moving` en lotes consecutivos
- **THEN** el evento `stopped` se publica antes que el `moving` y ambos caen en la misma partición
