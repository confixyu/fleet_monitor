# Spec Delta

## ADDED Requirements

### Requirement: Límites de herramientas y de datos hacia el LLM
Cada paso del modelo SHALL ejecutar como máximo 4 llamadas a herramientas; las que sobren MUST recibir un resultado de error sin ejecutarse. Los nombres de zona y las placas enviados al LLM MUST truncarse a 80 caracteres (controles A1 y A3).

#### Scenario: Demasiadas herramientas en un paso
- **WHEN** el modelo pide 6 herramientas en un solo paso
- **THEN** se ejecutan 4 y las otras 2 reciben un error de "demasiadas herramientas" sin llamar a `fleet-api`

#### Scenario: Nombre de zona enorme
- **WHEN** una zona tiene un nombre de 5.000 caracteres
- **THEN** el resultado que recibe el LLM contiene como máximo 80 caracteres de ese nombre

### Requirement: Configuración coherente de plazos
El agente SHALL negarse a arrancar si `LLM_TIMEOUT_S` es mayor o igual que el plazo total de la pregunta (`AGENT_DEADLINE_S`), con un mensaje claro.

#### Scenario: Timeout del LLM mayor que el plazo
- **WHEN** se configura `LLM_TIMEOUT_S=40` con un plazo de 30 s
- **THEN** el servicio no arranca e indica que el timeout del LLM debe ser menor que el plazo
