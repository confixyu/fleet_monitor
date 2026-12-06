# offline-telemetry-sync Specification

## Purpose

Que ningún punto capturado se pierda ni se duplique aunque el teléfono pase horas sin red, se cierre la app o falle el servidor, enviando lo acumulado en bloque al reconectar.

## Requirements

### Requirement: Escritura local primero
Todo punto capturado SHALL escribirse primero en la cola SQLite con estado `pending`, haya red o no. No hay otro camino de envío (RF-41).

#### Scenario: Sin red
- **WHEN** se capturan 100 puntos sin red
- **THEN** los 100 quedan en la cola como `pending` y ninguno se pierde

### Requirement: Sincronización por lotes
El `SyncEngine` SHALL tomar hasta 500 puntos `pending`, los más antiguos primero, marcarlos `in_flight` con un `batch_id` nuevo y enviarlos en un solo `POST /v1/telemetry/batches` con `Idempotency-Key` igual al `batch_id`, gzip y un timeout de 15 s. Mientras queden pendientes, MUST enviar el siguiente lote de inmediato. Solo un ciclo de sincronización corre a la vez (RF-42).

#### Scenario: Reconexión tras horas sin red
- **WHEN** vuelve la red con 1.200 puntos pendientes
- **THEN** se envían tres lotes seguidos (500, 500 y 200), del más antiguo al más reciente, y la cola queda vacía

#### Scenario: Ciclos concurrentes
- **WHEN** el temporizador y la vuelta a primer plano disparan la sincronización al mismo tiempo
- **THEN** solo corre un ciclo

### Requirement: Resultado del envío
Con `202`, los puntos `accepted` SHALL borrarse de la cola y los `rejected` pasar a `quarantined`. Con `400`, `413`, `415` o `422`, el lote MUST pasar a `quarantined`. Con `401` o `403`, la sincronización MUST pausarse conservando los puntos. Con `429`, `503`, otro `5xx`, otro `4xx`, timeout o sin red, los puntos MUST volver a `pending` y el siguiente intento esperar el `Retry-After` o un backoff exponencial con jitter completo (base 2 s, tope 5 min) (RF-42, control M4).

#### Scenario: Aceptación parcial
- **WHEN** el servidor responde `202` con 498 aceptados y 2 rechazados
- **THEN** los 498 se borran de la cola y los 2 quedan `quarantined`

#### Scenario: Servidor caído
- **WHEN** el servidor responde `503` con `Retry-After: 30`
- **THEN** los puntos vuelven a `pending` y no hay otro intento antes de 30 s

#### Scenario: Error de validación
- **WHEN** el servidor responde `422`
- **THEN** el lote pasa a `quarantined` y no se reenvía

#### Scenario: Ráfaga de lotes rechazados
- **WHEN** el servidor rechaza 3 lotes seguidos
- **THEN** el ciclo se pausa con backoff y no sigue vaciando la cola hacia la cuarentena

#### Scenario: Error 4xx que no es del lote
- **WHEN** el servidor responde `404` o `408`
- **THEN** los puntos vuelven a `pending` y se reintenta con backoff, sin cuarentena

#### Scenario: Dispositivo no autorizado
- **WHEN** el servidor responde `401`
- **THEN** la sincronización se pausa, la UI muestra "dispositivo no autorizado" y los puntos siguen en la cola

### Requirement: Sin pérdidas ni duplicados ante cierres
Al iniciar la app, todos los puntos `in_flight` SHALL volver a `pending`. Cada punto conserva su `event_id`, así que un reenvío nunca crea un duplicado en el servidor (RF-44).

#### Scenario: App cerrada a mitad de un envío
- **WHEN** la app se cierra con un lote `in_flight` y se abre de nuevo
- **THEN** esos puntos vuelven a `pending` y se reenvían con los mismos `event_id`

### Requirement: Ventana de 24 horas
La cola SHALL conservar los puntos de hasta 24 h sin red. Los más antiguos que 24 h, que el servidor rechazaría como `too_old`, MUST descartarse empezando por el más antiguo, y la UI lo avisa (RNF-05).

#### Scenario: Más de 24 h sin red
- **WHEN** hay puntos con `recorded_at` de hace 25 h
- **THEN** se descartan antes de enviar y la UI muestra cuántos se descartaron

### Requirement: Estado visible de la sincronización
La pantalla principal SHALL mostrar el número de puntos pendientes y la hora del último sync correcto (RF-43).

#### Scenario: Pendientes y último sync
- **WHEN** hay 37 puntos pendientes y el último sync correcto fue a las 10:15
- **THEN** la pantalla muestra "37 pendientes" y "último sync 10:15"

### Requirement: Último sync persistente
La hora del último sync correcto SHALL guardarse en la base local y MUST mostrarse al reabrir la app, antes de cualquier envío nuevo (RF-43).

#### Scenario: Reinicio de la app
- **WHEN** hubo un sync correcto a las 10:15 y la app se cierra y se vuelve a abrir sin red
- **THEN** la pantalla principal muestra "último sync 10:15"

### Requirement: Respuesta visible de la sincronización manual
Al pulsar "Sincronizar ahora", el botón SHALL mostrar "Sincronizando…" y quedar deshabilitado mientras dura el ciclo; al terminar, la app MUST mostrar un aviso breve con el resultado: "Nada pendiente", "N puntos enviados" (con ", el resto se reintentará" si el ciclo se detuvo después de enviar), "N puntos rechazados por el servidor", "Sin conexión, se reintentará" o "Dispositivo no autorizado". Las sincronizaciones automáticas MUST NOT mostrar avisos (RF-43).

#### Scenario: Nada pendiente
- **WHEN** no hay puntos pendientes y el conductor pulsa "Sincronizar ahora"
- **THEN** aparece el aviso "Nada pendiente"

#### Scenario: Puntos enviados
- **WHEN** hay 3 puntos pendientes, el conductor pulsa "Sincronizar ahora" y el servidor acepta los 3
- **THEN** el botón muestra "Sincronizando…" durante el envío y después aparece "3 puntos enviados"

#### Scenario: Sin conexión
- **WHEN** hay pendientes, no hay red y el conductor pulsa "Sincronizar ahora"
- **THEN** aparece "Sin conexión, se reintentará" y los puntos siguen pendientes

#### Scenario: Envío parcial
- **WHEN** se envía un lote de 500 puntos y el siguiente lote encuentra el servidor caído
- **THEN** aparece "500 puntos enviados, el resto se reintentará", no "Sin conexión"
