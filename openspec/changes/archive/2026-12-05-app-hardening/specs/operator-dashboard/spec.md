# Spec Delta

## ADDED Requirements

### Requirement: Sesión vencida
Si al reabrir el flujo en vivo la sesión ya no es válida (`401`), el dashboard SHALL cerrar la sesión local y mostrar el login, sin reintentar el flujo. Un mensaje del flujo con JSON inválido MUST ignorarse sin romper la página (RF-24, control F1).

#### Scenario: Sesión vencida con el dashboard abierto
- **WHEN** la sesión vence y el flujo en vivo se cierra
- **THEN** el dashboard comprueba la sesión, recibe `401` y muestra el login

#### Scenario: Mensaje mal formado
- **WHEN** llega un evento `vehicles.updated` con JSON inválido
- **THEN** se ignora, el mapa sigue con el último estado y la página no muestra errores
