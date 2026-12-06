# Spec Delta

## ADDED Requirements

### Requirement: Último sync persistente
La hora del último sync correcto SHALL guardarse en la base local y MUST mostrarse al reabrir la app, antes de cualquier envío nuevo (RF-43).

#### Scenario: Reinicio de la app
- **WHEN** hubo un sync correcto a las 10:15 y la app se cierra y se vuelve a abrir sin red
- **THEN** la pantalla principal muestra "último sync 10:15"
