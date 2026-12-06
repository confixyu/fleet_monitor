# operator-dashboard Specification

## Purpose

Dar al operador una página web donde inicia sesión y ve la flota en un mapa y las alertas en tiempo real, sabiendo siempre si los datos están en vivo.

## Requirements

### Requirement: Login del operador
El dashboard SHALL mostrar un formulario de login cuando no hay sesión y pasar al mapa tras un inicio correcto. La sesión vive solo en la cookie: el dashboard MUST NOT guardar tokens en `localStorage`, `sessionStorage` ni en la URL (RF-20, control F1).

#### Scenario: Inicio correcto, paso a paso (manual)
- **WHEN** con el sistema levantado se abre `http://localhost:8080` y se ingresan el correo y la contraseña del operador semilla
- **THEN** aparece el mapa con los vehículos y no hay ningún token en `localStorage` ni en `sessionStorage`

### Requirement: Mapa en vivo
El dashboard SHALL mostrar cada vehículo en un mapa, con un color por estado (`moving`, `stopped`, `offline`), y actualizar su posición con los eventos del flujo SSE (RF-21).

#### Scenario: Flota en movimiento, paso a paso (manual)
- **WHEN** con la sesión iniciada se ejecuta `make load`
- **THEN** los vehículos aparecen y se mueven en el mapa, y los detenidos cambian de color

### Requirement: Alertas en tiempo real
El dashboard SHALL mostrar las alertas abiertas y agregar al inicio de la lista cada alerta nueva sin recargar la página. El texto se muestra como texto, nunca como HTML (RF-22, control F2).

#### Scenario: Alerta nueva
- **WHEN** se genera una alerta mientras el operador tiene el dashboard abierto
- **THEN** aparece en el panel de alertas en menos de 3 segundos

#### Scenario: Abuso con HTML en el mensaje
- **WHEN** una alerta trae `<img src=x onerror=alert(1)>` en el mensaje
- **THEN** se muestra como texto literal y no se ejecuta nada

### Requirement: Estado de la conexión
El dashboard SHALL indicar si el flujo en vivo está conectado, reconectando o caído (RF-24).

#### Scenario: API detenida
- **WHEN** se detiene `fleet-api` con el dashboard abierto
- **THEN** el indicador pasa a "reconectando" y, al volver la API, a "conectado" con un `snapshot` nuevo

### Requirement: Peticiones solo al mismo origen
El dashboard SHALL hacer sus peticiones a rutas relativas del mismo origen, con `credentials: "include"` solo hacia ellas (control F4).

#### Scenario: Peticiones
- **WHEN** se inspeccionan las peticiones del dashboard
- **THEN** todas van a `/v1/*` del mismo origen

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

### Requirement: Sesión vencida
Si al reabrir el flujo en vivo la sesión ya no es válida (`401`), el dashboard SHALL cerrar la sesión local y mostrar el login, sin reintentar el flujo. Un mensaje del flujo con JSON inválido MUST ignorarse sin romper la página (RF-24, control F1).

#### Scenario: Sesión vencida con el dashboard abierto
- **WHEN** la sesión vence y el flujo en vivo se cierra
- **THEN** el dashboard comprueba la sesión, recibe `401` y muestra el login

#### Scenario: Mensaje mal formado
- **WHEN** llega un evento `vehicles.updated` con JSON inválido
- **THEN** se ignora, el mapa sigue con el último estado y la página no muestra errores
