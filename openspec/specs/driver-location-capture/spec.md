# driver-location-capture Specification

## Purpose

Capturar la posición del vehículo desde el teléfono del conductor mientras la app está abierta, con el token del dispositivo guardado de forma segura.

## Requirements

### Requirement: Captura en primer plano
La app SHALL capturar la posición con la app en primer plano, con un intervalo configurable (5 s por defecto) y una distancia mínima de 10 m, y escribir cada punto en la cola local con un `event_id` UUIDv7 y `recorded_at` en UTC. Si se niega el permiso de ubicación, MUST mostrar el motivo y no capturar (RF-40).

#### Scenario: Captura con permiso, paso a paso (manual)
- **WHEN** en un emulador con ubicación simulada se concede el permiso y se inicia la captura
- **THEN** el contador de pendientes aumenta con cada posición nueva

#### Scenario: Permiso denegado
- **WHEN** el usuario niega el permiso de ubicación
- **THEN** la pantalla explica que sin permiso no se captura, y la cola no recibe puntos

### Requirement: Token del dispositivo en almacenamiento seguro
El token del dispositivo SHALL configurarse en una pantalla de la app y guardarse solo en el almacenamiento seguro del sistema (Keychain o Keystore). MUST NOT guardarse en SQLite, en preferencias, en el código ni en `--dart-define`, y MUST NOT aparecer en logs (control M1).

#### Scenario: Token guardado
- **WHEN** el conductor pega su token y lo guarda
- **THEN** el token queda en el almacenamiento seguro y no aparece en la base de datos local

#### Scenario: Sin token
- **WHEN** la app abre sin token configurado
- **THEN** muestra la pantalla de configuración y no intenta sincronizar

### Requirement: Configuración segura de la plataforma
El build de Android SHALL declarar `android:allowBackup="false"` y pedir solo ubicación en primer plano. El flavor `prod` MUST permitir solo HTTPS, y el flavor `dev` MUST permitir HTTP en claro solo hacia el host de desarrollo. El build de release MUST estar ofuscado y no registrar coordenadas (controles M2, M3 y M5).

#### Scenario: Revisión del manifiesto
- **WHEN** se inspeccionan el manifiesto y la configuración de red de cada flavor
- **THEN** `allowBackup` es `false`, no hay permiso de ubicación en segundo plano, `prod` no permite tráfico en claro y `dev` solo lo permite hacia el host de desarrollo
