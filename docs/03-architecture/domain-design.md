# Diseño del dominio: DDD y SOLID

> Cómo se aplican Domain-Driven Design y SOLID en el sistema, con reglas **verificables** que Claude Code debe cumplir y que el subagente `architecture-guardian` audita. Complementa la estructura en capas de [README.md §5](README.md#5-componentes-c4-nivel-3-estructura-interna-de-cada-servicio).

## 1. Subdominios y bounded contexts

| Bounded context | Tipo de subdominio | Servicio | Responsabilidad | Lenguaje propio |
|---|---|---|---|---|
| **Fleet Tracking** | **Core** (la ventaja del producto) | `processor` | Convertir puntos en estado, detenciones, zonas y alertas | `VehicleState`, `Stop`, `AlertPolicy`, hora del evento |
| Telemetry Ingestion | Soporte | `ingestion` | Aceptar lotes autenticados y publicarlos | `TelemetryBatch`, `DeviceIdentity`, aceptado/rechazado |
| Fleet Operations (lectura) | Soporte | `fleet-api` | Servir vistas de la flota y tiempo real a operadores | `VehicleView`, `StoppedVehicleView`, snapshot |
| Operational Assistant | Soporte | `agent` | Responder preguntas usando herramientas de lectura | `Question`, `Tool`, `AgentEvent` |
| Identity & Access | Genérico | `fleet.shared.security` + `fleet-api` | Dispositivos, operadores, tokens, sesiones | `Principal`, `DeviceToken`, `Session` |
| Field Capture | Soporte (edge) | App móvil | Capturar y sincronizar sin red | `PendingPoint`, `SyncEngine` |

El glosario de cada contexto está en [glossary.md](../01-problem/glossary.md). El mismo término puede tener matices distintos por contexto: un "vehículo" en Fleet Tracking es un agregado con reglas; en Fleet Operations es una vista de solo lectura.

## 2. Mapa de contextos

```mermaid
flowchart LR
  FC["Field Capture<br/>(móvil)"] -->|"Conformist<br/>contrato telemetry-batch.v1"| TI["Telemetry Ingestion"]
  TI -->|"Published Language<br/>telemetry.raw.v1 (Kafka)"| FT["Fleet Tracking<br/>(core)"]
  FT -->|"Published Language<br/>eventos de dominio en Kafka"| FO["Fleet Operations<br/>(lectura)"]
  OA["Operational Assistant"] -->|"Customer / Supplier<br/>Open Host Service: API REST"| FO
  OA -->|"Anticorruption Layer<br/>ModelFactory + adaptador LangGraph"| LLM[["Proveedor LLM"]]
  IA["Identity & Access"] -.->|"Shared Kernel mínimo<br/>Principal, verificación JWT"| TI & FO & OA
```

| Relación | Patrón | Consecuencia |
|---|---|---|
| Móvil → Ingesta | *Conformist* al contrato publicado | El móvil no impone su modelo; se adapta al JSON Schema |
| Ingesta → Tracking, Tracking → Operations | *Published Language* (JSON Schema + AsyncAPI) | Los contextos se acoplan a un contrato versionado, no a modelos internos |
| Assistant → Operations | *Customer/Supplier* sobre un *Open Host Service* | El agente consume la misma API pública que el dashboard; no lee tablas |
| Assistant → LLM | *Anticorruption Layer* | El modelo del proveedor nunca entra al dominio (ADR-008) |
| Identity & Access | *Shared Kernel* **mínimo** en `fleet.shared` | Solo `Principal` y verificación de tokens; nada de negocio |

**Regla:** los contextos se comunican por contratos (eventos o API), nunca compartiendo tablas ni importando modelos de otro contexto (`import-linter`).

## 3. Modelo del core: Fleet Tracking

### 3.1 Agregado `VehicleTracking` (raíz: `vehicle_id`)

Encapsula el estado de seguimiento de un vehículo y es la **unidad de consistencia**: todas las reglas de un punto nuevo se aplican dentro del agregado, en una transacción por vehículo.

```mermaid
classDiagram
  class VehicleTracking {
    <<Aggregate Root>>
    VehicleId id
    VehicleStatus status
    GeoPoint last_location
    EventTime last_seen_at
    ReceivedTime last_received_at
    OpenStop? open_stop
    ZoneRef? current_zone
    apply(point, zone, policy) list~DomainEvent~
    mark_offline(now) list~DomainEvent~
    evaluate_prolonged_stop(now, policy) list~DomainEvent~
  }
  class OpenStop {
    <<Entity>>
    StopId id
    GeoPoint anchor
    EventTime started_at
    bool alerted
  }
  class GeoPoint {
    <<Value Object>>
    float lat
    float lon
    distance_to(other) Meters
  }
  class EventTime { <<Value Object>> }
  class ReceivedTime { <<Value Object>> }
  class ZoneRef {
    <<Value Object>>
    ZoneId id
    str name
    ZoneType type
  }
  class AlertPolicy {
    <<Policy / Specification>>
    is_prolonged_stop_in_critical_zone(tracking, now) bool
  }
  class StopDetectionRules {
    <<Value Object>>
    speed_kmh, radius_m, min_seconds, exit_speed_kmh, exit_radius_m
  }
  VehicleTracking *-- OpenStop
  VehicleTracking --> GeoPoint
  VehicleTracking --> ZoneRef
  VehicleTracking ..> AlertPolicy
  VehicleTracking ..> StopDetectionRules
```

### 3.2 Invariantes (las protege el agregado, no la base de datos ni el caso de uso)

| # | Invariante | Cómo se protege |
|---|---|---|
| I1 | El estado nunca retrocede en el tiempo | `apply()` ignora puntos con `recorded_at ≤ last_seen_at` (devuelve "tardío") |
| I2 | Como máximo una detención abierta por vehículo | `open_stop` es único; respaldo en la base: índice único parcial |
| I3 | Una sola alerta por detención | `OpenStop.alerted`; respaldo: `UNIQUE (alert_type, stop_id)` |
| I4 | Solo los puntos en vivo generan alertas en vivo | `apply()` recibe la clasificación en vivo/diferido y la política la respeta |
| I5 | Una detención solo existe tras superar el tiempo mínimo dentro del radio | `StopDetectionRules` con histéresis |
| I6 | Hora del evento y hora de recepción no se confunden | Tipos distintos (`EventTime`, `ReceivedTime`): mezclarlos es un error de tipos (`mypy --strict`) |

La base de datos repite las invariantes críticas (I2, I3) como **defensa en profundidad**, no como sustituto del modelo.

### 3.3 Eventos de dominio

| Evento de dominio | Cuándo | Se publica como |
|---|---|---|
| `VehicleMoved` | Nueva posición sin cambio de estado | `vehicle.state-changed.v1` |
| `VehicleStatusChanged` | `moving` ↔ `stopped`, → `offline` | `vehicle.state-changed.v1` |
| `StopStarted` / `StopEnded` | Apertura y cierre de una detención | Persistencia en `fleet.stops` (interno) |
| `ProlongedStopInCriticalZoneDetected` | La política se cumple por primera vez para una detención | `alerts.v1` |

Los eventos de dominio son objetos del dominio; su traducción a los mensajes de Kafka (contratos) ocurre en `infrastructure` con un *mapper*. Si mañana cambia el contrato, el dominio no se entera.

### 3.4 Puertos del contexto

| Puerto (`application/ports.py`) | Implementación (`infrastructure`) | Principio |
|---|---|---|
| `VehicleTrackingRepository` (`get_many`, `save_many`) | asyncpg sobre `fleet.vehicle_state` + `fleet.stops` | Repositorio **por agregado**, no por tabla |
| `TelemetryHistory` (`append_many`) | `INSERT … ON CONFLICT DO NOTHING` en la hypertable | Solo agregar (*append-only*) |
| `ZoneLocator` (`locate_many(points)`) | Consulta PostGIS por lote | El dominio no sabe de SQL ni de PostGIS |
| `DomainEventPublisher` (`publish_many`) | Productor Kafka + *mapper* a contratos | |
| `Clock` (`now()`) | Reloj del sistema / reloj falso en pruebas | Tiempo controlable |

### 3.5 Caso de uso `ProcessTelemetryBatch`

Orquesta, no decide: carga los agregados afectados, consulta zonas, llama a `VehicleTracking.apply()` para cada punto en orden, guarda, publica los eventos y devuelve un resumen. **Toda decisión de negocio vive en el agregado o en la política.** Un caso de uso con `if` de negocio es un hallazgo de revisión.

## 4. Otros contextos (modelos más simples, a propósito)

| Contexto | Modelo | Por qué no es más rico |
|---|---|---|
| Telemetry Ingestion | `TelemetryBatch` con validación de rangos y tiempo; `DeviceIdentity` desde el token | Su trabajo es aceptar y publicar rápido; no tiene reglas de flota |
| Fleet Operations | Vistas de lectura (CQRS) | Es un modelo de lectura: sin invariantes que proteger |
| Operational Assistant | Caso de uso + herramientas tipadas | La "inteligencia" está en el LLM, aislado por la ACL |
| Field Capture | `SyncEngine` con máquina de estados | Lógica de sincronización, no de flota |

**DDD táctico solo donde hay complejidad de negocio** (el core). Aplicar agregados y eventos a un CRUD de lectura sería sobreingeniería.

## 5. SOLID aplicado (con ejemplos del diseño)

| Principio | Aplicación | Cómo se verifica |
|---|---|---|
| **S** (responsabilidad única) | Un caso de uso por intención (`ProcessTelemetryBatch`, `SweepVehicleStates`, `FindStoppedVehicles`); `StopDetectionRules`, `AlertPolicy` y `ZoneLocator` separados | `ruff` C901 (complejidad ciclomática ≤ 10) y PLR0913 (≤ 5 argumentos); revisión |
| **O** (abierto/cerrado) | Nuevas alertas = nuevas políticas (`AlertPolicy` como protocolo); nuevos proveedores LLM = nueva entrada en `ModelFactory`; nuevas herramientas del agente sin tocar el grafo | Una alerta nueva no modifica `VehicleTracking.apply()` |
| **L** (sustitución de Liskov) | Los *fakes* en memoria y los adaptadores reales cumplen el mismo contrato del puerto | La misma batería de pruebas de contrato corre contra el *fake* y contra el adaptador real (integración) |
| **I** (segregación de interfaces) | Puertos pequeños y específicos (`ZoneLocator`, `TelemetryHistory`), no un `Repository` genérico gigante | Revisión: puertos de ≤ 3 métodos |
| **D** (inversión de dependencias) | `domain` y `application` definen puertos; `infrastructure` los implementa; **inyección por constructor** y todo se conecta en `bootstrap.py` (ADR-018) | `import-linter` (contratos de capas y prohibidos) + revisión de DI1–DI10 |

Las reglas de código que hacen cumplir estos principios (inyección de dependencias, modularidad, idioma, buenas prácticas) están en [backend-guidelines.md](backend-guidelines.md).

## 6. Antipatrones prohibidos (hallazgos de revisión)

| Antipatrón | Señal | Corrección |
|---|---|---|
| Modelo anémico | Entidades solo con datos y toda la lógica en el caso de uso | Mover la regla al agregado o a una política |
| Servicio "Dios" | Un `FleetService` que hace de todo | Un caso de uso por intención |
| Repositorio por tabla | `StopsRepository`, `VehicleStateRepository` usados por separado para un mismo cambio | Repositorio por agregado |
| Fuga de infraestructura | Modelos Pydantic, filas de asyncpg o mensajes de Kafka dentro del dominio | *Mappers* en `infrastructure` / `interfaces` |
| Obsesión por primitivos | `float` para coordenadas, `datetime` para todo | Value objects (`GeoPoint`, `EventTime`, `ReceivedTime`, `Plate`) |
| Acoplamiento entre contextos | Importar modelos de otro servicio o leer sus tablas | Contratos (eventos o API) |
