# telemetry-history Specification

## Purpose

Guardar el histórico de puntos de telemetría publicados en el bus una sola vez cada uno, sin perder ninguno ante reinicios o caídas, y conservarlo con retención y compresión por política.

## Requirements

### Requirement: Persistencia idempotente del histórico
El procesador SHALL guardar cada punto de `telemetry.raw.v1` en el histórico una sola vez. Un punto con el mismo `vehicle_id` y `recorded_at` que uno ya guardado MUST ignorarse sin error. La inserción MUST hacerse por lotes (RF-04).

#### Scenario: Mensaje duplicado
- **WHEN** el mismo punto llega dos veces al procesador
- **THEN** el histórico contiene una sola fila para ese `vehicle_id` y `recorded_at`

#### Scenario: Lote reenviado por el dispositivo
- **WHEN** un dispositivo reenvía un lote ya persistido, con los mismos `event_id`
- **THEN** el número de filas del histórico no cambia

### Requirement: Confirmación solo después de persistir
El procesador SHALL confirmar los offsets de Kafka solo después de que el lote quedó guardado. La confirmación automática MUST estar desactivada. Si el proceso termina antes de confirmar, al reiniciar MUST reprocesar el lote sin perder ni duplicar puntos (RF-04).

#### Scenario: Reinicio a mitad de lote
- **WHEN** el procesador se detiene después de leer un lote y antes de confirmarlo, y luego se reinicia
- **THEN** el lote se vuelve a procesar y el histórico contiene cada punto exactamente una vez

#### Scenario: Apagado ordenado
- **WHEN** el procesador recibe `SIGTERM` con un lote en curso
- **THEN** termina de guardarlo, confirma los offsets y sale

### Requirement: Base de datos no disponible
Si la base de datos falla, el procesador SHALL dejar de consumir sin confirmar offsets y reintentar con backoff exponencial, jitter y un límite de espera. Al volver la base de datos, MUST continuar sin perder puntos.

#### Scenario: Caída y recuperación de la base de datos
- **WHEN** la base de datos deja de responder durante el consumo y vuelve después de un minuto
- **THEN** el procesador no confirma offsets mientras falla y, al volver, guarda todos los puntos pendientes sin duplicados

### Requirement: Mensaje que no cumple el contrato
Un mensaje de `telemetry.raw.v1` que no cumpla `telemetry-point.v1` SHALL enviarse a `telemetry.raw.dlq.v1` con su contenido original y cabeceras de etapa, motivo, partición y offset. Su offset se confirma solo cuando la DLQ confirma la escritura, y el resto de la partición sigue avanzando. Mientras la DLQ no esté disponible, el mensaje MUST NOT confirmarse ni descartarse. El log no incluye el contenido (RF-11).

#### Scenario: Mensaje inválido en el tópico
- **WHEN** aparece en `telemetry.raw.v1` un mensaje sin `vehicle_id`
- **THEN** el mensaje llega a `telemetry.raw.dlq.v1` con las cabeceras de etapa, motivo, partición y offset; los mensajes válidos siguientes de esa partición se procesan, y el log no incluye el contenido

#### Scenario: DLQ no disponible
- **WHEN** aparece un mensaje inválido y la DLQ no acepta escrituras
- **THEN** ese offset no se confirma, el envío se reintenta con backoff y el mensaje no se pierde; al volver la DLQ, el mensaje llega a ella

### Requirement: Hora del evento y hora de recepción
El histórico SHALL guardar por separado `recorded_at` (hora del evento, del dispositivo) y `received_at` (hora de recepción, del servidor), ambas con zona horaria UTC, junto con el `device_id` del token.

#### Scenario: Horas distintas
- **WHEN** se guarda un punto con `recorded_at` a las 10:00:00Z y `received_at` a las 10:00:02Z
- **THEN** la fila conserva ambos valores sin alterarlos

### Requirement: Retención y compresión por política
El histórico SHALL organizarse en bloques de 6 horas. Los datos de más de 7 días MUST comprimirse y los de más de 90 días MUST eliminarse mediante políticas de la base de datos, nunca con `DELETE` (RNF-07).

#### Scenario: Políticas configuradas
- **WHEN** se inspeccionan las políticas del histórico tras aplicar las migraciones
- **THEN** existen una política de compresión a 7 días y una de retención a 90 días, y el intervalo de bloque es de 6 horas

### Requirement: Acceso a datos parametrizado y con mínimo privilegio
El procesador SHALL acceder a la base de datos solo con su propio rol (insertar en el histórico y leer vehículos y dispositivos) y solo con consultas parametrizadas (controles D1 y D2).

#### Scenario: Consultas sin concatenación
- **WHEN** se ejecuta el análisis estático de seguridad sobre el código del procesador
- **THEN** no hay SQL construido con concatenación ni con f-strings

### Requirement: Logs sin coordenadas
Los logs del procesador SHALL registrar los conteos por lote (insertados y duplicados) y su duración, y MUST NOT incluir coordenadas ni el contenido de los mensajes (control D5).

#### Scenario: Lote procesado
- **WHEN** se procesa un lote
- **THEN** el log registra los conteos y la duración, sin `lat` ni `lon`

### Requirement: Salud del procesador
El procesador SHALL exponer `GET /health` sin autenticación dentro de la red interna, con `200 {"status": "ok"}` mientras el consumo esté activo (RNF-11).

#### Scenario: Comprobación de salud
- **WHEN** se consulta `/health` del procesador
- **THEN** la respuesta es `200` con `{"status": "ok"}`
