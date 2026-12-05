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
