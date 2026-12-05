# Spec Delta

## MODIFIED Requirements

### Requirement: Mensaje que no cumple el contrato
Un mensaje de `telemetry.raw.v1` que no cumpla `telemetry-point.v1` SHALL enviarse a `telemetry.raw.dlq.v1` con su contenido original y con cabeceras que indiquen la etapa, el motivo, la partición y el offset originales. Su offset se confirma solo después de que la DLQ confirme la escritura, y el resto de la partición sigue avanzando. Si la DLQ no está disponible, el mensaje MUST NOT confirmarse ni descartarse: se reintenta con backoff. El log registra partición, offset y motivo, sin el contenido (RF-11).

#### Scenario: Mensaje inválido en el tópico
- **WHEN** aparece en `telemetry.raw.v1` un mensaje sin `vehicle_id`
- **THEN** el mensaje llega a `telemetry.raw.dlq.v1` con las cabeceras de etapa, motivo, partición y offset; los mensajes válidos siguientes de esa partición se procesan, y el log no incluye el contenido

#### Scenario: DLQ no disponible
- **WHEN** aparece un mensaje inválido y la DLQ no acepta escrituras
- **THEN** ese offset no se confirma y el mensaje no se pierde; al volver la DLQ, el mensaje llega a ella
