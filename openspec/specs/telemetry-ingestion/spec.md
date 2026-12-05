# telemetry-ingestion Specification

## Purpose

Recibir de los dispositivos lotes de puntos de telemetría autenticados, validarlos estrictamente y publicarlos en el bus de eventos sin perder ni atribuir datos a un vehículo equivocado.

## Requirements

### Requirement: Autenticación del dispositivo
El servicio de ingesta SHALL aceptar `POST /v1/telemetry/batches` solo con un JWT de dispositivo en `Authorization: Bearer`, firmado con `EdDSA` y con `exp`, `aud=fleet-ingestion` e `iss` válidos. Cualquier otro caso MUST responder `401` sin procesar el cuerpo (RF-01, control B1).

#### Scenario: Token válido
- **WHEN** un dispositivo envía un lote válido con su token vigente
- **THEN** la respuesta es `202`

#### Scenario: Abuso con alg=none
- **WHEN** se envía un token con `alg=none` y sin firma
- **THEN** la respuesta es `401` y no se publica ningún punto

#### Scenario: Abuso con token vencido, otra audiencia u otra clave
- **WHEN** se envía un token vencido, o con `aud=fleet-dashboard`, o firmado con una clave distinta de la de dispositivos
- **THEN** la respuesta es `401` y no se publica ningún punto

#### Scenario: Sin token
- **WHEN** se envía un lote sin cabecera `Authorization`
- **THEN** la respuesta es `401`

### Requirement: El vehículo sale del token
El servicio de ingesta SHALL tomar `vehicle_id` y `device_id` exclusivamente del token. Un lote que incluya `vehicle_id` u otro campo no definido en `telemetry-batch.v1` MUST rechazarse con `422` sin publicar nada (RF-01, control B2).

#### Scenario: Abuso de suplantación de vehículo
- **WHEN** el dispositivo del vehículo A envía un lote con el campo `vehicle_id` del vehículo B
- **THEN** la respuesta es `422` y ningún punto se publica a nombre de B

#### Scenario: Puntos atribuidos al vehículo del token
- **WHEN** el dispositivo del vehículo A envía un lote válido
- **THEN** cada punto publicado lleva el `vehicle_id` y el `device_id` del token de A

### Requirement: Validación del lote y aceptación parcial
El servicio de ingesta SHALL validar el lote contra `telemetry-batch.v1` (sin campos extra, de 1 a 500 puntos) y cada punto por rango y tiempo. Un punto inválido MUST rechazarse con su `event_id` y su motivo (`out_of_range`, `future_timestamp` si supera en más de 5 min la hora del servidor, `too_old` si es anterior a la ventana offline de 24 h, `invalid_format`), sin afectar a los válidos (RF-02, control B3).

#### Scenario: Aceptación parcial
- **WHEN** un lote trae 3 puntos válidos y 1 con `lat` 91
- **THEN** la respuesta es `202` con 3 `event_id` en `accepted` y 1 en `rejected` con motivo `out_of_range`

#### Scenario: Fecha futura y fuera de ventana
- **WHEN** un punto tiene `recorded_at` 10 min en el futuro y otro, 25 h en el pasado
- **THEN** se rechazan con `future_timestamp` y `too_old`, respectivamente

#### Scenario: Todos los puntos rechazados
- **WHEN** todos los puntos de un lote son inválidos
- **THEN** la respuesta es `422` y no se publica nada

#### Scenario: Abuso con lote demasiado grande en puntos
- **WHEN** un lote trae 501 puntos
- **THEN** la respuesta es `422` y no se publica nada

### Requirement: Límites de tamaño y formato del cuerpo
El servicio de ingesta SHALL rechazar con `413` todo cuerpo mayor de 1 MB, medido al leerlo y también tras descomprimir gzip, sin cargarlo entero en memoria. Un `Content-Type` o `Content-Encoding` no soportado MUST responder `415`, y un JSON o gzip ilegible MUST responder `400` (control B4).

#### Scenario: Abuso con cuerpo de 2 MB
- **WHEN** se envía un cuerpo de 2 MB
- **THEN** la respuesta es `413`

#### Scenario: Abuso con bomba gzip
- **WHEN** se envía 1 KB de gzip que se expande a 100 MB
- **THEN** la respuesta es `413` y el proceso no agota su memoria

#### Scenario: Lote comprimido válido
- **WHEN** se envía un lote válido con `Content-Encoding: gzip`
- **THEN** la respuesta es `202`

### Requirement: Publicación en el bus de eventos
El servicio de ingesta SHALL publicar cada punto aceptado en `telemetry.raw.v1` conforme a `telemetry-point.v1`, con clave `vehicle_id` y `received_at` en UTC tomado del reloj del servidor. Solo MUST responder `202` cuando el broker confirmó la escritura de todos los aceptados. Si el broker no confirma a tiempo, MUST responder `503` con `Retry-After` (RF-03).

#### Scenario: Orden por vehículo
- **WHEN** se publican puntos de un mismo vehículo
- **THEN** todos usan la clave `vehicle_id` y caen en la misma partición

#### Scenario: Broker no disponible
- **WHEN** Kafka no está disponible al recibir un lote válido
- **THEN** la respuesta es `503` con `Retry-After` y el lote no se reporta como aceptado

#### Scenario: Lote reenviado
- **WHEN** el mismo lote (mismo `batch_id` y mismos `event_id`) llega dos veces
- **THEN** ambas respuestas son `202`; la duplicación se neutraliza al persistir (ver `telemetry-history`)

### Requirement: Errores sin detalles internos
Toda respuesta de error SHALL usar `application/problem+json` con `type`, `title`, `status` y `request_id`, y MUST NOT incluir trazas, rutas de código ni mensajes de excepción internos. El detalle va solo al log (control B5).

#### Scenario: Abuso que provoca un error interno
- **WHEN** una petición provoca una excepción no controlada
- **THEN** la respuesta es `500` con un cuerpo genérico y un `request_id`, sin traceback

### Requirement: Cabeceras de seguridad
Todas las respuestas del servicio de ingesta SHALL incluir `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` y `Cache-Control: no-store` (control B6).

#### Scenario: Cabeceras presentes
- **WHEN** se hace cualquier petición, válida o no
- **THEN** la respuesta incluye las tres cabeceras

### Requirement: Logs sin datos sensibles
Los logs del servicio de ingesta SHALL ser JSON estructurado con `service`, `event`, `request_id` y conteos, y MUST NOT contener tokens, coordenadas ni el cuerpo de la petición (control D5).

#### Scenario: Lote aceptado registrado sin coordenadas
- **WHEN** se acepta un lote
- **THEN** el log registra `batch_id` y los conteos de aceptados y rechazados, sin `lat`, `lon` ni el token

#### Scenario: Token inválido registrado sin el token
- **WHEN** falla la autenticación
- **THEN** el log registra el motivo sin incluir el token

### Requirement: Salud del servicio
El servicio de ingesta SHALL exponer `GET /health` sin autenticación, que responde `200 {"status": "ok"}` sin versiones ni datos internos (RNF-11).

#### Scenario: Comprobación de salud
- **WHEN** se consulta `/health`
- **THEN** la respuesta es `200` con `{"status": "ok"}`
