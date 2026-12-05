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

- **Estado privado.** El estado solo cambia con `apply` y `sweep`; fuera del agregado se lee con propiedades de solo lectura. `VehicleTracking.initial` crea el agregado de un vehículo sin estado y `VehicleTracking.restore` rehidrata uno guardado: valida las invariantes (por ejemplo, `STOPPED` sin detención abierta, o candidata y detención a la vez) y lanza `InconsistentTracking`. El repositorio solo usa esos dos constructores.
- **`apply`** devuelve `ApplyOutcome(kind, events)`: la clasificación del punto (`LATE`, `DEFERRED`, `LIVE`) y los eventos. Así el caso de uso cuenta puntos tardíos sin decidir nada.
- **`sweep(now, config, policies)`** es el único método de dominio para lo que el paso del tiempo cambia sin un punto nuevo: pasa a `offline` si el silencio supera `config.offline_after` (por hora de recepción) y, si no, evalúa las políticas **solo si el último punto aplicado fue en vivo** (I4). El silencio bloquea las alertas solo a partir de `offline_after`: antes de eso el vehículo sigue localizable y su detención puede alertar. El reloj de las alertas es la hora del evento (I6): el barrido solo conoce la hora del servidor. Un punto en vivo acota el reloj **atrasado** del dispositivo (a menos de `live_threshold` del servidor); el **adelantado** lo acota `FUTURE_TOLERANCE` (5 min, en la ingesta), que es más ancho, pero la conversión es conservadora (el instante del servidor nunca es posterior a una hora de evento adelantada, así que la alerta nunca sale antes de tiempo). Esa conversión está documentada y vive solo en el agregado.
- **`evaluate_alerts(now, policies)`** (privado: solo lo llaman `apply` y `sweep`) pregunta a cada política y respeta I3 por tipo (`OpenStop.raised`).
- **`AlertPolicy`** decide **y construye su evento** (`evaluate(tracking, now) -> AlertRaised | None`, con `AlertRaised(alert_type, severity, …)` genérico). Una alerta nueva es una política nueva inyectada en `bootstrap`: no cambia `VehicleTracking` ni los casos de uso (OCP).
- **`TrackingConfig`** reúne `rules`, `live_threshold` y `offline_after`, y comprueba que `offline_after > live_threshold`.

```mermaid
classDiagram
  class VehicleTracking {
    <<Aggregate Root>>
    VehicleId id
    VehicleStatus status
    GeoPoint last_location
    EventTime last_seen_at
    ReceivedTime last_received_at
    StopCandidate? candidate
    OpenStop? open_stop
    ZoneRef? current_zone
    restore(...) VehicleTracking
    apply(point, zones, config, policies) ApplyOutcome
    sweep(now, config, policies) list~DomainEvent~
    -evaluate_alerts(now, policies) list~DomainEvent~
  }
  class OpenStop {
    <<Value Object>>
    StopId id
    GeoPoint anchor
    EventTime started_at
    frozenset~AlertType~ raised
  }
  class ApplyOutcome {
    <<Value Object>>
    PointClass kind
    list~DomainEvent~ events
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
    <<Policy / Strategy>>
    AlertType alert_type
    evaluate(tracking, now) AlertRaised?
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
| I1 | El estado nunca retrocede en el tiempo | `apply()` ignora puntos con `recorded_at ≤ last_seen_at` (`ApplyOutcome` con `kind = LATE`, sin eventos) |
| I2 | Como máximo una detención abierta por vehículo | `open_stop` es único; respaldo en la base: índice único parcial |
| I3 | Una sola alerta por tipo y detención | `OpenStop.raised` (conjunto de `AlertType`); respaldo: `UNIQUE (alert_type, stop_id)` |
| I4 | Solo los datos en vivo generan alertas | `apply()` clasifica el punto y solo evalúa las políticas si es `LIVE`; `sweep()` solo las evalúa si el último punto aplicado fue en vivo |
| I5 | Una detención solo existe tras superar el tiempo mínimo dentro del radio | `StopDetectionRules` con histéresis |
| I6 | Hora del evento y hora de recepción no se confunden | Tipos distintos (`EventTime`, `ReceivedTime`): mezclarlos es un error de tipos (`mypy --strict`) |

La base de datos repite las invariantes críticas (I2, I3) como **defensa en profundidad**, no como sustituto del modelo.

### 3.3 Eventos de dominio

| Evento de dominio | Cuándo | Se publica como |
|---|---|---|
| `VehicleStateChanged` | Un punto nuevo se aplica (posición, estado o zona) o el vehículo pasa a `offline`. Lleva `StateEventId` (determinista) y `is_status_change` | `vehicle.state-changed.v1` |
| `StopStarted` / `StopEnded` | Apertura y cierre de una detención | Persistencia en `fleet.stops` (interno) |
| `AlertRaised` | Una política se cumple por primera vez para una detención (`alert_type`, `severity`) | `alerts.v1` |

Los eventos que tienen contrato se guardan en el *outbox* (tabla `fleet.outbox`) en la misma transacción que el estado y un *relay* los publica en Kafka con entrega al menos una vez. Los eventos de dominio son objetos del dominio; su traducción a los mensajes de Kafka (contratos) ocurre en `infrastructure` con un *mapper*. Si mañana cambia el contrato, el dominio no se entera.

### 3.4 Puertos del contexto

| Puerto (`application/ports.py`) | Implementación (`infrastructure`) | Principio |
|---|---|---|
| `VehicleTrackingRepository` (`get_many`, `save_many`, `find_sweep_candidates`) | asyncpg sobre `fleet.vehicle_state` + `fleet.stops` + `fleet.alerts` | Repositorio **por agregado**, no por tabla. `find_sweep_candidates` devuelve un superconjunto neutro y acotado (no repite ninguna regla de alerta) |
| `TelemetryHistory` (`append_many`) | `INSERT … ON CONFLICT DO NOTHING` en la hypertable | Solo agregar (*append-only*) |
| `ZoneLocator` (`locate_many(points)`) | Consulta PostGIS por lote | El dominio no sabe de SQL ni de PostGIS |
| `DomainEventOutbox` (`add_many`) | `INSERT … ON CONFLICT (event_id) DO NOTHING` en `fleet.outbox` con *mapper* a contratos | Los eventos se guardan con el estado; publicar es cosa del *relay* |
| `UnitOfWork` (`trackings`, `outbox`, `commit`) | Una transacción asyncpg; fábrica por transacción (excepción acotada a DI3: necesita la conexión que solo existe al abrirla) | Estado y outbox juntos o ninguno |
| `Clock` (`now() -> ReceivedTime`) | `ServerClock` sobre el reloj del sistema / reloj falso en pruebas | Tiempo controlable, ya como hora del servidor |

### 3.5 Caso de uso `ProcessTelemetryBatch`

Orquesta, no decide: guarda el histórico, consulta las zonas del lote (antes de abrir la transacción), carga los agregados afectados, llama a `VehicleTracking.apply()` para cada punto ordenado por `recorded_at`, guarda el estado y el *outbox* en una transacción y devuelve un resumen con lo que informan los `ApplyOutcome`. `SweepVehicleStates` solo carga los candidatos, llama a `VehicleTracking.sweep()`, guarda y escribe en el *outbox*. **Toda decisión de negocio vive en el agregado o en la política.** Un caso de uso con `if` de negocio es un hallazgo de revisión.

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
