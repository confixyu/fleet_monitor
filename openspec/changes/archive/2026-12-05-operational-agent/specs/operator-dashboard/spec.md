# Spec Delta

## ADDED Requirements

### Requirement: Chat con el asistente
El dashboard SHALL mostrar un panel de chat que envía la pregunta a `/v1/chat`, muestra la respuesta a medida que llega como texto plano (nunca HTML) e indica qué herramientas usó el agente. Si el asistente no está disponible, MUST mostrar el mensaje degradado y el resto del dashboard sigue funcionando (RF-32, RF-33, control A5).

#### Scenario: Pregunta y respuesta
- **WHEN** el operador escribe una pregunta y la envía
- **THEN** aparece la respuesta del asistente y el nombre de la herramienta usada

#### Scenario: Abuso con HTML en la respuesta
- **WHEN** la respuesta contiene `<img src=x onerror=alert(1)>`
- **THEN** se muestra como texto literal y no se ejecuta nada

#### Scenario: Asistente no disponible
- **WHEN** el flujo termina con `assistant_unavailable`
- **THEN** el chat muestra que el asistente no está disponible, y el mapa y las alertas siguen funcionando

### Requirement: Servicio no disponible frente a credenciales inválidas
El dashboard SHALL distinguir un fallo del servicio de unas credenciales inválidas: en el login, solo un `401` muestra "Credenciales inválidas" y un `5xx` o un error de red muestran "Servicio no disponible"; si la comprobación de sesión falla con `5xx` al cargar, MUST mostrar "Servicio no disponible" con un botón para reintentar, sin descartar la sesión (RF-20).

#### Scenario: API caída al recargar
- **WHEN** `fleet-api` no responde y el operador recarga el dashboard con una sesión válida
- **THEN** ve "Servicio no disponible" con "Reintentar", no el formulario de login, y al volver la API entra sin iniciar sesión de nuevo
