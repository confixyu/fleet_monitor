# device-provisioning Specification

## Purpose

Emitir a cada dispositivo registrado su propia credencial firmada, manteniendo la clave privada de firma aislada de todos los servicios, para que comprometer uno no permita suplantar dispositivos.

## Requirements

### Requirement: Emisión del token de un dispositivo
El aprovisionamiento SHALL emitir, para un dispositivo registrado y su vehículo, un JWT firmado con `EdDSA` con `sub` (el `device_id`), `vid` (el `vehicle_id`), `aud=fleet-ingestion`, `iss=fleet-monitor` y `exp` según `DEVICE_TOKEN_TTL_DAYS` (30 días por defecto). El token MUST ser aceptado por el servicio de ingesta (control B1).

#### Scenario: Token de un dispositivo semilla
- **WHEN** se ejecuta `make device-token DEVICE=<id> VEHICLE=<id>` con un dispositivo semilla y su vehículo
- **THEN** se obtiene un token cuyo `sub` y `vid` coinciden, y la ingesta lo acepta

#### Scenario: Dispositivo que no pertenece al vehículo
- **WHEN** se pide un token para un `device_id` que no existe o que no está asociado a ese `vehicle_id`
- **THEN** no se emite ningún token y se informa el motivo

### Requirement: Clave privada aislada
La clave privada de firma de dispositivos SHALL existir solo en `secrets/` y ser accesible solo por el aprovisionamiento. Ningún contenedor de servicio MUST recibirla: los servicios solo reciben la clave pública. El código del aprovisionamiento MUST NOT formar parte de la imagen de los servicios (control I3, ADR-017).

#### Scenario: Abuso de un servicio comprometido
- **WHEN** se inspeccionan los secretos y el sistema de archivos de cada contenedor del sistema en ejecución
- **THEN** ninguno contiene la clave privada de dispositivos y la imagen de los servicios no incluye el script de aprovisionamiento

#### Scenario: Claves separadas por propósito
- **WHEN** se generan las claves con `make keys`
- **THEN** existen dos pares Ed25519 distintos, uno para dispositivos y otro para sesiones, con la clave privada legible solo por su propietario

### Requirement: Tokens para la simulación
El aprovisionamiento SHALL poder emitir los tokens de todos los dispositivos semilla de una vez, en un archivo que git ignora, para que el simulador envíe cada lote con el token de su propio dispositivo.

#### Scenario: Tokens del simulador
- **WHEN** se generan los tokens de la simulación
- **THEN** hay un token por dispositivo semilla, el archivo está fuera de git y ningún token aparece en los logs de los servicios
