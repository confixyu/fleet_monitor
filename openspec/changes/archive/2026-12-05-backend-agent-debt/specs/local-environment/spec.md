# Spec Delta

## ADDED Requirements

### Requirement: Red propia de la API de operadores
`fleet-api` SHALL estar solo en una red interna compartida con `dashboard` y `agent`; `ingestion` y `k6` MUST NOT poder conectarse a ella (control I3).

#### Scenario: La ingesta no alcanza la API de operadores
- **WHEN** desde el contenedor `ingestion` se intenta conectar a `fleet-api:8000`
- **THEN** la conexión falla, y el dashboard y el agente siguen llegando a `fleet-api`
