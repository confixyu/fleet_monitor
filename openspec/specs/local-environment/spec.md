# local-environment Specification

## Purpose

Levantar el sistema completo en una máquina local con un solo comando, de forma reproducible y endurecida: salud por servicio, mínimo privilegio en la base de datos, secretos por contenedor y nada expuesto sin necesidad.

## Requirements

### Requirement: Arranque con un comando
Con `.env` completado y las claves generadas, `make up` SHALL levantar Kafka, la base de datos, la creación de tópicos, las migraciones con semillas, `ingestion` y `processor`. Cada servicio MUST arrancar solo cuando sus dependencias están sanas (RF-52, RNF-11).

#### Scenario: Máquina limpia, paso a paso (manual)
- **WHEN** en una máquina limpia se ejecutan `cp .env.example .env` (completando los valores), `make keys`, `make up` y luego `make ps`
- **THEN** todos los servicios de larga duración aparecen como `healthy`, y los de inicialización (tópicos, migraciones) terminaron con código 0

#### Scenario: Reinicio sin pérdida
- **WHEN** se ejecuta `make down` y luego `make up`
- **THEN** los datos de Kafka y de la base de datos se conservan y las migraciones no fallan al volver a aplicarse

### Requirement: Tópicos creados explícitamente
Los tópicos SHALL crearse al arrancar con sus particiones y su retención (`telemetry.raw.v1`: 12 particiones y 7 días), y la creación automática de tópicos del broker MUST estar desactivada.

#### Scenario: Tópico de telemetría
- **WHEN** termina la inicialización de tópicos
- **THEN** `telemetry.raw.v1` existe con 12 particiones y 7 días de retención, y publicar en un tópico inexistente falla

### Requirement: Mínimo privilegio en la base de datos
Cada servicio SHALL conectarse con su propio rol y solo los permisos que necesita, con un `statement_timeout` por rol. Ningún servicio MUST usar el superusuario; el superusuario solo lo usan las migraciones (controles D2 y D3).

#### Scenario: Abuso de escritura con el rol de lectura
- **WHEN** el rol de verificación (`verify_ro`) intenta insertar en el histórico
- **THEN** la base de datos rechaza la operación por falta de permisos

#### Scenario: Consulta que excede su tiempo
- **WHEN** una consulta del rol del procesador supera su `statement_timeout`
- **THEN** la base de datos la cancela

### Requirement: Nada expuesto sin necesidad
Kafka y la base de datos SHALL NOT publicarse en la red del anfitrión, salvo en `127.0.0.1` para depuración. La ingesta MUST publicarse en `127.0.0.1` por defecto y en `0.0.0.0` solo si se configura `INGESTION_BIND` para un teléfono físico (controles D4 e I4).

#### Scenario: Puertos publicados (manual)
- **WHEN** se listan los puertos publicados con `docker compose ps` tras `make up` con la configuración por defecto
- **THEN** todos los puertos están ligados a `127.0.0.1`

### Requirement: Contenedores endurecidos
Todas las imágenes SHALL tener versión fijada, sin etiquetas flotantes como `latest`. Los servicios propios MUST ejecutarse con un usuario no root, con sistema de archivos de solo lectura salvo `/tmp` (control I1).

#### Scenario: Usuario no root
- **WHEN** se consulta el usuario de los contenedores `ingestion` y `processor` en ejecución
- **THEN** no es `root`

#### Scenario: Imágenes fijadas
- **WHEN** se revisa la definición de Compose
- **THEN** ninguna imagen usa la etiqueta `latest` ni carece de versión

### Requirement: Secretos por contenedor
Cada contenedor SHALL recibir solo los secretos que necesita. La ingesta recibe solo la clave pública de dispositivos, el procesador solo la contraseña de su rol, y los secretos no se incluyen en las imágenes (control I3).

#### Scenario: Ingesta sin acceso a la base de datos
- **WHEN** se inspeccionan las variables y los secretos del contenedor `ingestion`
- **THEN** no hay credenciales de base de datos ni claves privadas

### Requirement: Red propia de la API de operadores
`fleet-api` SHALL estar solo en una red interna compartida con `dashboard` y `agent`; `ingestion` y `k6` MUST NOT poder conectarse a ella (control I3).

#### Scenario: La ingesta no alcanza la API de operadores
- **WHEN** desde el contenedor `ingestion` se intenta conectar a `fleet-api:8000`
- **THEN** la conexión falla, y el dashboard y el agente siguen llegando a `fleet-api`
