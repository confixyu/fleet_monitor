# Spec Delta

## ADDED Requirements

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
