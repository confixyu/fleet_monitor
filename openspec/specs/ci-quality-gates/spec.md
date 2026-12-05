# ci-quality-gates Specification

## Purpose

Verificar automáticamente en la integración continua que el backend, su arquitectura y las specs siguen cumpliendo las reglas del proyecto, sin depender de lo que afirme quien hizo el cambio.

## Requirements

### Requirement: Verificación del backend en cada cambio
La CI SHALL ejecutar, en cada push y pull request que toque `services/backend/`, `contracts/` u `openspec/`: formato y lint, tipos estrictos, reglas de arquitectura (`import-linter`), pruebas unitarias, pruebas de integración con Kafka y TimescaleDB reales, y la validación de las specs. Cualquier fallo MUST hacer fallar el workflow (RNF-09).

#### Scenario: Violación de capas
- **WHEN** un cambio hace que el dominio importe un framework
- **THEN** el workflow falla en el paso de `import-linter`

#### Scenario: Spec inválida
- **WHEN** un cambio deja una spec o la configuración de OpenSpec en un estado que `make spec-check` rechaza
- **THEN** el workflow falla

#### Scenario: Cambio fuera del backend
- **WHEN** un push solo modifica `apps/mobile/`
- **THEN** este workflow no se ejecuta

### Requirement: Workflow con privilegios mínimos
El workflow SHALL declarar `permissions: contents: read` y referenciar las acciones de terceros por SHA de commit, no por etiqueta (control S5).

#### Scenario: Acciones fijadas
- **WHEN** se revisa el workflow
- **THEN** cada `uses:` de terceros apunta a un SHA completo y los permisos son de solo lectura
