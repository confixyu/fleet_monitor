# Design doc: Fleet Monitor

> Documento de diseño de Fleet Monitor: plataforma de monitoreo de flota con telemetría de alta concurrencia, procesamiento de streams, dashboard en tiempo real, app móvil offline-first y un agente de IA para consultas operativas.
> Resume las decisiones y el diseño completo en un solo lugar; cada sección enlaza al documento de detalle correspondiente.

| | |
|---|---|
| **Fecha** | 2026-12-05 |
| **Alcance** | Backend (4 servicios), base de datos, bus de eventos, dashboard, app móvil, agente, infraestructura |
| **Decisiones** | [ADR-001 a ADR-018](02-adr/README.md) |
| **Lenguaje ubicuo** | [glossary.md](01-problem/glossary.md) |

## Contenido

1. [Resumen](#1-resumen)
2. [Contexto y problema](#2-contexto-y-problema)
3. [Objetivos y no objetivos](#3-objetivos-y-no-objetivos)
4. [Requisitos y capacidad](#4-requisitos-y-capacidad)
5. [Contexto de alto nivel](#5-contexto-de-alto-nivel)
6. [Decisiones tecnológicas](#6-decisiones-tecnológicas)
7. [Diseño de bajo nivel](#7-diseño-de-bajo-nivel)
8. [Base de datos y eventos](#8-base-de-datos-y-eventos)
9. [API y contratos](#9-api-y-contratos)
10. [Seguridad](#10-seguridad)
11. [Resiliencia](#11-resiliencia)
12. [Observabilidad](#12-observabilidad)
13. [Estrategia de pruebas](#13-estrategia-de-pruebas)
14. [Despliegue](#14-despliegue)
15. [Arquitectura agéntica: cómo se construye con IA](#15-arquitectura-agéntica-cómo-se-construye-con-ia)
16. [Riesgos y compromisos](#16-riesgos-y-compromisos)
17. [Evolución](#17-evolución)
18. [Referencias](#18-referencias)

---

## 1. Resumen

**Qué hace el sistema.** El teléfono de cada conductor registra su posición y la guarda en el propio teléfono. Cuando hay señal, la envía al servidor en paquetes. El servidor revisa cada paquete, lo guarda y calcula el estado de cada vehículo: si se mueve, si está detenido o si perdió la señal. Cuando un vehículo pasa demasiado tiempo detenido en una zona peligrosa, se genera una alerta. El operador ve todo en un mapa que se actualiza solo y puede hacer preguntas por chat a un asistente de IA.

Tres ideas guían el diseño:

1. **Ningún dato se pierde ni se repite:** cada posición lleva una marca única desde el teléfono, así el sistema reconoce lo que ya recibió. Además, nada se da por terminado hasta que está guardado.
2. **Una sola base de datos:** PostgreSQL guarda todo. Con dos extensiones maneja el historial de posiciones (TimescaleDB) y los mapas de zonas (PostGIS). Así, preguntas como "¿quién lleva 20 minutos detenido en una zona crítica?" se responden en un solo lugar, y hay menos piezas que pueden fallar o que hay que proteger. El historial es la única parte con un manejo especial, porque es la única que crece millones de filas al día.
3. **Piezas separadas y fáciles de cambiar:** cada parte del sistema hace una sola cosa y se comunica con las demás mediante reglas claras. Cambiar una pieza, por ejemplo el proveedor de IA, no obliga a reescribir el resto, y unas herramientas automáticas comprueban que esas reglas se respeten.

### 1.1 Las cuatro garantías

#### Idempotencia: recibir algo dos veces no lo duplica

Con mala señal, el teléfono a veces no sabe si su envío llegó, y lo repite. El sistema está preparado para eso: cada posición tiene un identificador único, y si llega otra vez, simplemente se ignora. Con las alertas pasa lo mismo: una detención genera una sola alerta, aunque se procese varias veces. Por eso reintentar siempre es seguro.

```mermaid
flowchart LR
  A["Posición enviada 3 veces"] --> B{"¿Ya la tenemos?"}
  B -->|"No"| C["Se guarda"]
  B -->|"Sí"| D["Se ignora"]
```

#### Resiliencia: si algo falla, no se pierde nada

- El teléfono guarda cada posición y solo la borra cuando el servidor confirma que la recibió.
- Si la base de datos falla, los datos esperan en una cola (Kafka) y se procesan cuando vuelve.
- Si una pieza deja de responder, el sistema deja de insistir por un momento y responde "no disponible", en lugar de quedarse esperando.
- Si cae el chat, el mapa y las alertas siguen funcionando.

#### Seguridad: cada uno solo puede hacer lo suyo

- Cada teléfono tiene su propia credencial y solo puede reportar por su propio vehículo.
- Los operadores entran con usuario y contraseña, y la sesión se guarda de forma que el código de la página no puede leerla.
- Todo lo que llega se revisa, y lo que no cumple las reglas se rechaza.
- Cada parte del sistema tiene solo los permisos que necesita. El asistente de IA solo puede consultar, nunca modificar.
- Los registros (logs) no guardan contraseñas, claves ni ubicaciones.

#### Estabilidad: el sistema aguanta los picos

- Las posiciones viajan en paquetes y no una por una: miles de posiciones son pocas peticiones.
- Cuando muchos teléfonos recuperan la señal a la vez, la cola absorbe el pico y el servidor lo procesa a su ritmo.
- Si hace falta más capacidad, se agregan más copias del procesador.
- Hay límites de tamaño, de frecuencia y de tiempo, para que nadie pueda saturar el sistema.
- Las pruebas de carga incluyen envíos repetidos y con errores, y comprueban que no se pierde ni se duplica nada.

El detalle técnico de cada tema está en las secciones 7 a 13.

## 2. Contexto y problema

Una empresa tiene miles de vehículos en la calle y hoy:

- No sabe con certeza dónde está cada vehículo ni qué está haciendo.
- Se entera tarde de los riesgos, por ejemplo, un vehículo detenido demasiado tiempo en una zona peligrosa.
- Para responder una pregunta sobre la flota, alguien tiene que buscar y cruzar datos a mano.

Además, los conductores pasan por zonas sin señal. Una solución que necesite internet todo el tiempo perdería datos justo en esos lugares, que suelen ser los más importantes.

**Quién usa el sistema:**

| Quién | Qué necesita | Cómo lo usa |
|---|---|---|
| Conductor | Que su posición se envíe sola, haya señal o no | App en el teléfono |
| Operador | Ver la flota en vivo, recibir alertas y hacer preguntas | Página web con mapa y chat |
| Administrador | Registrar vehículos, teléfonos, zonas y operadores | Por ahora, con datos cargados de antemano |
| Equipo técnico | Comprobar que el sistema aguanta carga y fallas | Pruebas automáticas |

Detalle: [problem-statement.md](01-problem/problem-statement.md).

## 3. Objetivos y no objetivos

### Qué debe lograr

| Objetivo | Cómo sabemos que se cumple |
|---|---|
| No perder posiciones aunque no haya señal | El teléfono guarda hasta 24 horas de datos sin conexión y los envía después |
| Recibir muchos datos a la vez | Preparado para 5.000 vehículos enviando su posición cada 5 segundos, y para picos 10 veces mayores |
| Saber el estado de cada vehículo y detectar riesgos | Cada vehículo aparece en movimiento, detenido o sin señal, y una detención larga en zona peligrosa genera una sola alerta |
| Mostrar la flota en vivo | Un cambio aparece en el mapa en menos de 3 segundos |
| Responder preguntas sobre la flota | El asistente responde con datos reales y, si no los tiene, lo dice en lugar de inventar |
| Funcionar bien bajo carga y con fallas | En las pruebas, con envíos repetidos y con errores, no se pierde ni se duplica ningún dato |

### Qué queda fuera, por ahora

- Registrar la posición con la app cerrada (solo funciona con la app abierta).
- Desplegar en la nube (la configuración existe y se revisa, pero el sistema corre en local).
- Pantallas para editar zonas, gestionar usuarios o atender varias empresas.
- Otros protocolos de envío pensados para dispositivos GPS dedicados (MQTT).
- Rutas, mantenimiento y facturación.

## 4. Requisitos y capacidad

### 4.1 Qué debe hacer el sistema

| Parte | Qué hace |
|---|---|
| Recepción de datos | Recibe las posiciones en paquetes de hasta 500, acepta las correctas y avisa cuáles rechazó |
| Procesamiento | Guarda el historial sin repetidos, sabe si cada vehículo se mueve, está detenido o perdió la señal, detecta en qué zona está y genera una sola alerta por cada detención larga en zona peligrosa |
| Página del operador | Inicio de sesión, mapa y alertas en vivo, y consultas de vehículos, detenidos y alertas abiertas |
| Asistente de IA | Responde preguntas en lenguaje natural, muestra qué consulta hizo y avisa con claridad si no puede responder |
| App del conductor | Registra la posición, la guarda en el teléfono, la envía cuando hay señal, muestra cuántas posiciones faltan por enviar y no pierde nada si la app se cierra |

Lista completa, con criterios de aceptación: [requirements.md](01-problem/requirements.md).

### 4.2 Qué tan bien debe hacerlo

| Aspecto | Meta |
|---|---|
| Tamaño | 5.000 vehículos enviando su posición cada 5 segundos, con picos 10 veces mayores |
| Rapidez | Recibir un paquete toma menos de 0,3 segundos, y un cambio llega al mapa en menos de 3 segundos |
| Datos confiables | Ni pérdidas ni repetidos, aunque haya envíos duplicados o con errores |
| Sin señal | El teléfono aguanta hasta 24 horas sin conexión sin perder posiciones |
| Fallas parciales | Si falla una parte (el asistente de IA, su proveedor o la consulta de datos), el resto del sistema sigue funcionando |
| Historial | Las posiciones se guardan 90 días; los resúmenes, 1 año |
| Fácil de mantener | Reglas de organización del código que se comprueban automáticamente |
| Proveedor de IA | Se puede cambiar de proveedor sin cambiar el código |

### 4.3 Capacidad en números

| Dato | Valor aproximado |
|---|---|
| Posiciones por segundo | 1.000 en lo normal; 10.000 en un pico (muchos teléfonos recuperan la señal a la vez) |
| Envíos al servidor por segundo | Unos 2 en lo normal y 20 en un pico, porque cada envío lleva hasta 500 posiciones |
| Posiciones por día | 86 millones (unos 10 GB) |
| Espacio para 90 días | Unos 90 GB, porque el historial antiguo se comprime unas 10 veces |
| Procesadores en paralelo | Hasta 12, si hace falta más capacidad |

Estos números explican tres decisiones: enviar las posiciones **en paquetes** (pocas peticiones aunque haya muchos datos), **organizar el historial por bloques de 6 horas** (el bloque que se está escribiendo cabe en memoria y se mantiene rápido) y permitir **hasta 12 procesadores en paralelo** (se puede crecer agregando copias). El cálculo detallado está en [requirements.md §4](01-problem/requirements.md#4-capacidad-cálculo-de-referencia) y en el [ADR-004](02-adr/ADR-004-persistencia-timescaledb-postgis.md).

## 5. Contexto de alto nivel

### 5.1 Contexto del sistema (C4, nivel 1)

```mermaid
flowchart TB
  DRV(["Conductor"])
  OPS(["Operador"])
  QA(["Equipo técnico / QA"])

  subgraph SYS["Fleet Monitor"]
    CORE["Plataforma de monitoreo de flota"]
  end

  LLM[["Proveedor LLM<br/>(OpenAI, intercambiable)"]]
  TILES[["Proveedor de teselas<br/>(OpenStreetMap)"]]

  DRV -->|"posición vía app móvil"| CORE
  OPS -->|"mapa, alertas, chat"| CORE
  QA -->|"carga y caos con k6"| CORE
  CORE -->|"preguntas + herramientas"| LLM
  OPS -.->|"teselas del mapa"| TILES
```

### 5.2 Contenedores (C4, nivel 2)

```mermaid
flowchart LR
  subgraph Clients["Clientes"]
    APP["App conductor<br/>Flutter + SQLite"]
    K6["k6<br/>simulador / carga / caos"]
    BROWSER["Navegador del operador"]
  end

  subgraph Platform["Plataforma (Docker Compose)"]
    NGINX["dashboard<br/>nginx: SPA + proxy /v1"]
    ING["ingestion<br/>FastAPI"]
    KAFKA[("Kafka<br/>KRaft")]
    PROC["processor<br/>consumidor + sweeper"]
    DB[("PostgreSQL<br/>TimescaleDB + PostGIS")]
    API["fleet-api<br/>REST + SSE + login"]
    AG["agent<br/>FastAPI + LangGraph"]
  end

  LLM[["LLM"]]

  APP -->|"POST /v1/telemetry/batches<br/>JWT de dispositivo"| ING
  K6 -->|"igual que el móvil"| ING
  ING -->|"telemetry.raw.v1"| KAFKA
  KAFKA --> PROC
  PROC -->|"histórico, estado, detenciones, alertas"| DB
  PROC -->|"vehicle.state-changed.v1<br/>alerts.v1, DLQ"| KAFKA
  KAFKA -->|"state-changed, alerts"| API
  API -->|"solo lectura"| DB
  BROWSER --> NGINX
  NGINX -->|"/v1/* REST y SSE"| API
  NGINX -->|"/v1/chat"| AG
  AG -->|"HTTP + timeout + breaker"| API
  AG -->|"timeout + breaker"| LLM
  AG -->|"checkpoints"| DB
```

### 5.3 Estilo arquitectónico

| Estilo | Aplicación |
|---|---|
| **Microservicios orientados a eventos** | Cuatro servicios comunicados por Kafka y, en un único punto, por HTTP (`agent → fleet-api`) |
| **CQRS ligero** | La escritura (`ingestion → Kafka → processor`) está separada de la lectura (`fleet-api`, `agent`). El modelo de lectura es `vehicle_state`, no la hypertable |
| **Clean Architecture (hexagonal)** | Dentro de cada servicio, con capas verificadas por `import-linter` |
| **DDD táctico solo en el core** | El agregado `VehicleTracking` (Fleet Tracking) concentra las reglas; los demás contextos son simples a propósito |
| **Un proyecto Python, cuatro procesos** | Misma imagen y distinto comando; los servicios son independientes en ejecución y solo comparten `fleet.shared` |

### 5.4 Responsabilidades

| Servicio | Hace | No hace |
|---|---|---|
| `ingestion` | Verifica el JWT del dispositivo, valida el lote, aplica límites y publica en Kafka | Acceder a la base de datos; aplicar reglas de negocio |
| `processor` | Persiste el histórico, actualiza el estado, detecta detenciones y zonas, emite eventos y alertas; ejecuta el *sweeper* periódico | Exponer una API de negocio |
| `fleet-api` | Login de operadores, consultas REST tipadas, SSE agregado por segundo | Escribir telemetría o estado |
| `agent` | Interpretar preguntas y responder con herramientas de solo lectura sobre `fleet-api` | Acceder a las tablas de la flota, ejecutar SQL o escribir |
| `dashboard` (nginx) | Servir la SPA, hacer de proxy inverso en el mismo origen y añadir cabeceras de seguridad | Lógica de negocio |

### 5.5 Bounded contexts

| Contexto | Tipo | Servicio | Relación |
|---|---|---|---|
| **Fleet Tracking** | **Core** | `processor` | Publica eventos de dominio como *Published Language* (contratos Kafka) |
| Telemetry Ingestion | Soporte | `ingestion` | Conformista con el contrato del lote; publica `telemetry.raw.v1` |
| Fleet Operations (lectura) | Soporte | `fleet-api` | *Open Host Service* (API REST) para el dashboard y el agente |
| Operational Assistant | Soporte | `agent` | *Anticorruption Layer* frente al LLM |
| Identity & Access | Genérico | `fleet.shared.security` + `fleet-api` | *Shared Kernel* mínimo: `Principal` y verificación de JWT |
| Field Capture | Soporte (edge) | App móvil | Conformista con `telemetry-batch.v1` |

Detalle: [architecture/README.md](03-architecture/README.md) y [domain-design.md](03-architecture/domain-design.md).

## 6. Decisiones tecnológicas

Cada fila resume un ADR: qué se eligió, frente a qué alternativas y por qué.

| Tema | Decisión | Alternativas descartadas | Por qué | ADR |
|---|---|---|---|---|
| Repositorio | Monorepo | Un repositorio por componente | Contratos compartidos sin publicar paquetes; cambios coordinados en un solo PR; contexto completo para la IA | [001](02-adr/ADR-001-monorepo.md) |
| Backend | Python + FastAPI (async) | Go, Node.js | Ecosistema de IA nativo (LangGraph), Pydantic para validación estricta, OpenAPI automático. La carga es de I/O; si la CPU limita, se reescribe solo el procesador en Go (criterio de salida medible) | [002](02-adr/ADR-002-backend-python-fastapi.md) |
| Bus de eventos | Apache Kafka (KRaft), cliente `aiokafka` | RabbitMQ, NATS JetStream, Redis Streams, Postgres como cola | Log persistente y re-procesable, orden por clave, grupos de consumidores independientes, buffer ante picos | [003](02-adr/ADR-003-bus-de-eventos-kafka.md) |
| Base de datos | PostgreSQL + TimescaleDB + PostGIS, con `asyncpg` y migraciones Alembic con SQL explícito | PostgreSQL puro con particionado nativo, InfluxDB, ClickHouse | "Postgres primero": un solo motor para tiempo, espacio y relaciones. TimescaleDB solo en tablas que cumplen 5 criterios; el estado actual va en una tabla normal (sin Redis) | [004](02-adr/ADR-004-persistencia-timescaledb-postgis.md) |
| Tiempo real | SSE con agregación por segundo | WebSockets, polling | El flujo es servidor → cliente; SSE es HTTP normal, reconecta solo con `Last-Event-ID` y usa la cookie de sesión | [006](02-adr/ADR-006-tiempo-real-sse.md) |
| Agente | LangGraph, aislado como adaptador | Semantic Kernel, Pydantic AI, bucle propio | Grafo explícito, checkpointer en Postgres, *streaming* y límite de recursión incorporados | [007](02-adr/ADR-007-framework-agente-langgraph.md) |
| LLM | OpenAI como principal (ADR-019), independiente del proveedor; Anthropic seleccionable por configuración; *fallback* en Could | SDK directo en todo el código, gateway de LLM | Modelo por configuración (`LLM_*`) a través de una fábrica (`openai`/`anthropic`); evals con varios proveedores en Could | [008](02-adr/ADR-008-llm-claude-independiente-del-proveedor.md) |
| Dashboard | React + TypeScript (Vite), MapLibre GL, TanStack Query, Zustand; nginx en el mismo origen | — | Mapa WebGL para miles de marcadores; tipos generados desde OpenAPI; mismo origen sin CORS | [009](02-adr/ADR-009-dashboard-react.md) |
| Móvil | Flutter + `drift` (SQLite) + Riverpod | React Native | Una base de código; SQLite tipado con transacciones; `SyncEngine` en Dart puro y testeable | [010](02-adr/ADR-010-app-movil-flutter.md) |
| Protocolo de ingesta | HTTPS con lotes JSON (gzip) | MQTT, gRPC | Encaja con la sincronización en bloque, atraviesa cualquier red y se prueba fácil con k6 | [011](02-adr/ADR-011-ingesta-https-por-lotes.md) |
| Contratos | JSON Schema versionado + AsyncAPI en `contracts/` | Avro/Protobuf + Schema Registry | Legible y validable en Python, TypeScript, Dart y k6, sin infraestructura adicional | [012](02-adr/ADR-012-contratos-json-schema.md) |
| Circuit breaker | Implementación propia en `fleet.shared.resilience` | `pybreaker`, `aiobreaker`, service mesh | Async nativo, reloj inyectable, métricas a medida, sin dependencias | [013](02-adr/ADR-013-circuit-breaker.md) |
| Observabilidad | Logs JSON, métricas Prometheus, trazas OpenTelemetry | — | Estándares abiertos; incremental: logs y salud primero | [014](02-adr/ADR-014-observabilidad.md) |
| Infraestructura | Docker Compose local + Terraform de AWS validado en CI | Despliegue real | IaC verificable con `fmt`, `validate`, `tflint` y `checkov`, sin costo de nube | [015](02-adr/ADR-015-iac-terraform-aws.md) |
| Carga y caos | k6 como simulador y como prueba de carga | JMeter, simulador Python + k6 | Una sola herramienta versionable, con umbrales que hacen fallar la prueba | [016](02-adr/ADR-016-carga-y-caos-k6.md) |
| Seguridad | JWT Ed25519 por dispositivo, sesión en cookie `HttpOnly`, límites de consumo | API key compartida | Suplantación imposible por diseño; ningún token en URLs ni en `localStorage` | [017](02-adr/ADR-017-modelo-de-seguridad.md) |
| Inyección de dependencias | Manual, por constructor, con composition root (`bootstrap.py`) | Contenedor de DI, `Depends` como contenedor | Explícita, tipada y auditable, sin dependencias nuevas | [018](02-adr/ADR-018-inyeccion-de-dependencias.md) |

## 7. Diseño de bajo nivel

### 7.1 Estructura interna de cada servicio

```mermaid
flowchart TB
  subgraph Module["fleet.&lt;servicio&gt;"]
    IF["interfaces<br/>routers FastAPI, consumidores Kafka,<br/>schemas Pydantic, auth"]
    INF["infrastructure<br/>asyncpg, aiokafka, httpx,<br/>breakers, LangGraph, SDK LLM"]
    APPL["application<br/>casos de uso + puertos (Protocol)"]
    DOM["domain<br/>agregados, value objects, políticas"]
    BOOT["bootstrap.py<br/>composition root"]
  end
  SH["fleet.shared<br/>config, logging, resiliencia, reloj, seguridad"]

  BOOT --> IF & INF
  IF --> APPL
  INF --> APPL
  APPL --> DOM
  IF & INF & APPL -.-> SH
```

| Regla | Verificación |
|---|---|
| `domain` es Python puro (sin FastAPI, Pydantic, drivers, LangGraph ni SDKs) | `import-linter` |
| `application` define los puertos (`Protocol`, ≤ 3 métodos) y un caso de uso por intención | `import-linter` + revisión |
| **Inyección por constructor**; solo `bootstrap.py` instancia adaptadores y gestiona su ciclo de vida | Revisión (DI1–DI10) |
| Un servicio nunca importa a otro; solo comparten `fleet.shared` | `import-linter` |
| Complejidad ciclomática ≤ 10 y ≤ 5 argumentos por función | `ruff` C901, PLR0913 |
| Código en inglés; documentación en español | Revisión |

Detalle: [backend-guidelines.md](03-architecture/backend-guidelines.md).

### 7.2 Modelo del core: agregado `VehicleTracking`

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
    apply(point, zones, config, policies) list~DomainEvent~
    sweep(now, config, policies) list~DomainEvent~
  }
  class OpenStop {
    <<Entity>>
    StopId id
    GeoPoint anchor
    EventTime started_at
    bool alerted
  }
  class AlertPolicy {
    <<Policy>>
    is_prolonged_stop_in_critical_zone(tracking, now) bool
  }
  class StopDetectionRules {
    <<Value Object>>
    speed_kmh, radius_m, min_seconds, exit_speed_kmh, exit_radius_m
  }
  VehicleTracking *-- OpenStop
  VehicleTracking ..> AlertPolicy
  VehicleTracking ..> StopDetectionRules
```

| # | Invariante | Protección (dominio) | Defensa en profundidad (base de datos) |
|---|---|---|---|
| I1 | El estado nunca retrocede en el tiempo | `apply()` ignora `recorded_at ≤ last_seen_at` | `UPSERT` condicional |
| I2 | Como máximo una detención abierta por vehículo | `open_stop` único | Índice único parcial |
| I3 | Una sola alerta por detención | `OpenStop.alerted` | `UNIQUE (alert_type, stop_id)` |
| I4 | Solo los puntos en vivo generan alertas en vivo | Clasificación en vivo/diferido | — |
| I5 | Una detención existe solo tras el tiempo mínimo dentro del radio | `StopDetectionRules` con histéresis | — |
| I6 | La hora del evento y la de recepción no se confunden | Tipos distintos `EventTime` / `ReceivedTime` (`mypy --strict`) | Columnas separadas |

**Eventos de dominio:** `VehicleMoved`, `VehicleStatusChanged`, `StopStarted`, `StopEnded` y `ProlongedStopInCriticalZoneDetected`. Un *mapper* de `infrastructure` los traduce a los contratos de Kafka.

### 7.3 Máquina de estados de un vehículo

```mermaid
stateDiagram-v2
  [*] --> moving
  moving --> candidate: velocidad < 3 km/h (se fija el ancla)
  candidate --> moving: se aleja > 30 m o acelera
  candidate --> stopped: > 60 s dentro del radio
  stopped --> moving: ≥ 5 km/h o > 50 m del ancla
  moving --> offline: sweeper, sin puntos > 5 min
  stopped --> offline: sweeper, sin puntos > 5 min
  offline --> moving: llega un punto nuevo
```

La **histéresis** (entrar por debajo de 3 km/h y 30 m, salir a partir de 5 km/h o 50 m) evita que el ruido del GPS haga oscilar el estado. `stopped_since` usa siempre la hora del evento.

### 7.4 Flujo principal: del teléfono al dashboard

```mermaid
sequenceDiagram
  autonumber
  participant M as App móvil
  participant I as ingestion
  participant K as Kafka
  participant P as processor
  participant D as PostgreSQL
  participant F as fleet-api
  participant B as Dashboard

  M->>M: INSERT del punto en SQLite (siempre)
  M->>I: POST /v1/telemetry/batches (JWT, gzip, Idempotency-Key)
  I->>I: Verifica JWT, vehicle_id desde el token, valida contrato y límites
  I->>K: Publica telemetry.raw.v1 (clave vehicle_id, acks=all)
  I-->>M: 202 con aceptados y rechazados
  M->>M: Borra los aceptados de la cola
  K->>P: getmany (hasta 500 mensajes)
  P->>D: INSERT histórico ON CONFLICT DO NOTHING
  P->>D: Zonas por lote (PostGIS)
  P->>P: VehicleTracking.apply() por vehículo, en orden de recorded_at
  P->>D: Transacción: UPSERT vehicle_state, stops, alerts
  P->>K: vehicle.state-changed.v1 y alerts.v1
  P->>K: Commit de offsets (después de persistir)
  K->>F: Eventos de estado y alertas
  F->>B: SSE vehicles.updated (máx. 1/s) y alert.created (inmediato)
```

### 7.5 Procesamiento de streams

| Garantía | Mecanismo |
|---|---|
| Sin pérdidas | Commit de offsets solo después de persistir y publicar; ante un error no se confirma y Kafka reentrega |
| Sin duplicados | `ON CONFLICT DO NOTHING` sobre `(vehicle_id, recorded_at)`; alertas únicas por detención |
| Estado monótono | `vehicle_state` avanza solo si `recorded_at > last_seen_at` |
| Orden por vehículo | Clave de partición `vehicle_id`; dentro de un lote se ordena por `recorded_at` |
| Sin alertas falsas por datos tardíos | Las alertas en vivo solo salen de puntos en vivo |

**Clasificación de cada punto:**

| Clase | Condición | Histórico | Estado | Alertas |
|---|---|---|---|---|
| Duplicado | Ya existe `(vehicle_id, recorded_at)` | Ignorado | Sin cambios | No |
| Tardío | `recorded_at ≤ last_seen_at` | Se guarda | Sin cambios | No |
| Nuevo diferido | Más reciente, pero recibido más de 120 s después | Se guarda | Se actualiza | No en vivo |
| En vivo | Más reciente y recibido dentro de 120 s | Se guarda | Se actualiza | Sí |

Un **sweeper** corre cada 30 s, con exclusión mutua mediante `pg_try_advisory_lock`. Marca como `offline` los vehículos sin puntos recientes y evalúa las detenciones prolongadas de los vehículos que dejaron de enviar puntos. Los mensajes inválidos van a la **DLQ** con el motivo en los headers, sin bloquear la partición.

Detalle: [stream-processing.md](05-data/stream-processing.md) y [flows.md](03-architecture/flows.md).

### 7.6 Tiempo real

- `fleet-api` consume `vehicle.state-changed.v1` y `alerts.v1` con un grupo de consumidores **por instancia**, de modo que cada instancia ve todos los eventos.
- **Agregación (*coalescing*):** guarda el último estado de cada vehículo y emite como máximo un `vehicles.updated` por segundo con los que cambiaron. A 1.000 actualizaciones/s, el navegador recibe 1 mensaje/s y no 1.000.
- Al conectar o reconectar se envía un `snapshot`; las alertas llevan `id` para `Last-Event-ID`; hay un `heartbeat` cada 15 s.
- Autenticación por cookie de sesión, porque `EventSource` no admite cabeceras y el token nunca va en la URL.

### 7.7 Agente operativo

```mermaid
flowchart LR
  S((START)) --> G["guard<br/>límites y validación"]
  G --> A["agent<br/>LLM + herramientas"]
  A -->|"tool_calls"| T["tools<br/>timeout 5 s + breaker"]
  T --> A
  A -->|"respuesta final"| E((END))
  G -->|"límite excedido"| E
```

| Aspecto | Diseño |
|---|---|
| Herramientas | `find_stopped_vehicles`, `get_vehicle_status`, `list_active_alerts`: tipadas, solo lectura, resultados acotados (máx. 50 vehículos). `fleet_summary` y `get_vehicle_track` quedan como evolución |
| Acceso a datos | Solo a través de `fleet-api`, con el token del operador. Nunca SQL ni acceso a tablas |
| Límites | 6 pasos, 30 s en total, 5 s por herramienta (presupuesto que incluye sus reintentos), 10 preguntas/min por operador, mensajes de 1 a 1.000 caracteres |
| Independencia del proveedor | `AgentRuntime` (puerto) → `LangGraphRuntime` → `ModelFactory` configurada por `LLM_*` (`openai` o `anthropic`); el *fallback* (§7.7, abajo) está diseñado, no implementado |
| Seguridad | Los resultados de las herramientas son datos no confiables (defensa frente a inyección indirecta); no revela su configuración ni su prompt |
| Degradación | Con el breaker del LLM abierto, `assistant_unavailable` en < 1 s; con `fleet-api` caída, "datos no disponibles", sin inventar |

#### Estrategia de *fallback* del LLM

> **Estado:** diseñado, no implementado en el MVP. Hoy, si el proveedor falla o su circuito está abierto, el asistente responde `assistant_unavailable` y el mapa y las alertas siguen funcionando. Las variables `LLM_FALLBACK_*` no se leen todavía.

**En pocas palabras:** si el proveedor principal (OpenAI) falla, el asistente responde con un segundo proveedor en la nube. Si ese también falla, avisa que no está disponible. El mapa y las alertas nunca dependen de esto.

```mermaid
flowchart LR
  Q["Pregunta"] --> P{"¿Proveedor principal<br/>disponible?"}
  P -->|"Sí"| C["OpenAI"]
  C -->|"Responde"| OK["Respuesta"]
  C -->|"Falla"| F{"¿Fallback configurado<br/>y disponible?"}
  P -->|"No (breaker abierto)"| F
  F -->|"Sí"| S["Segundo proveedor"]
  S -->|"Responde"| OK
  S -->|"Falla"| X["Asistente no disponible"]
  F -->|"No"| X
```

| Situación | Qué pasa |
|---|---|
| El principal responde | Respuesta normal |
| El principal falla (timeout de 20 s o error tras su único reintento) | La misma pregunta se envía al *fallback* |
| El breaker del principal está abierto | Va directo al *fallback*, sin esperar al principal |
| El *fallback* también falla, o su breaker está abierto | `assistant_unavailable`; si ambos breakers están abiertos, en menos de 1 s |
| No hay *fallback* configurado (`LLM_FALLBACK_PROVIDER` vacío) | `assistant_unavailable` |
| El principal ya empezó a responder y se corta | No se cambia de proveedor a mitad de una respuesta: se informa el error |

**Reglas:**

- **Límite de tiempo:** todo ocurre dentro de los 30 s por pregunta. El *fallback* usa el tiempo que quede.
- **Breakers independientes:** cada proveedor tiene su propio circuit breaker. Cuando el del principal se recupera (prueba exitosa tras 30 s), las preguntas vuelven solas al proveedor principal.
- **Mismo comportamiento:** los dos proveedores usan el mismo prompt neutral y las mismas herramientas tipadas. Las evals se ejecutan contra ambos para comprobar que el *fallback* responde bien.
- **Configuración y secretos:**
  - El *fallback* se configura solo con `LLM_FALLBACK_PROVIDER`, `LLM_FALLBACK_MODEL` y `LLM_FALLBACK_API_KEY`.
  - La clave solo llega al contenedor `agent`.
  - En AWS, la variable `llm_fallback_provider` de Terraform crea su secreto en Secrets Manager y lo inyecta. Si está vacía, no se crea nada.
- **Visibilidad:** las métricas y los logs del agente llevan el proveedor y el modelo, así se ve cuándo y cuánto se usa el *fallback*. Al *fallback* se le envían los mismos datos mínimos que al principal.
- **Dependencia:** elegir el proveedor concreto implica añadir su paquete de integración en `infrastructure/llm/`, y eso requiere aprobación (nombre y versión).

Detalle: [agent-design.md](08-agent/agent-design.md) y [ADR-008](02-adr/ADR-008-llm-claude-independiente-del-proveedor.md) con [ADR-019](02-adr/ADR-019-openai-como-proveedor-llm-principal.md).

### 7.8 App móvil offline-first

**Principio:** todo punto se escribe primero en SQLite, haya red o no (patrón *outbox* en el dispositivo). Estar offline significa simplemente que la cola crece.

```mermaid
stateDiagram-v2
  [*] --> pending: capturado (INSERT local)
  pending --> in_flight: incluido en un lote
  in_flight --> [*]: 202 aceptado, se borra
  in_flight --> quarantined: rechazado o 422
  in_flight --> pending: timeout, 5xx, 429 o sin red (backoff)
  quarantined --> [*]: se descarta tras 7 días
```

| Regla | Valor |
|---|---|
| Disparadores del sync | Conectividad recuperada, cada 15 s, app en primer plano, o ≥ 50 puntos pendientes |
| Lote | Hasta 500 puntos, los más antiguos primero, gzip, `Idempotency-Key`, timeout de 15 s |
| Reintentos | Backoff exponencial con jitter completo: base 2 s, máximo 5 min; respeta `Retry-After` |
| Límite de la cola | 24 horas, la misma ventana que acepta el servidor; lo más antiguo se descarta y la app avisa |
| Arquitectura | `domain` (Dart puro: `SyncEngine`, `RetryPolicy`) / `data` / `presentation`, con dependencias inyectadas |

Detalle: [offline-first.md](07-mobile/offline-first.md).

## 8. Base de datos y eventos

### 8.1 Esquemas y propiedad

| Esquema | Contenido | Escribe | Lee |
|---|---|---|---|
| `telemetry` | Histórico de puntos (hypertable) | `processor_rw` | `fleet_api`, `verify_ro` |
| `fleet` | Vehículos, dispositivos, zonas, estado actual, detenciones, alertas | `processor_rw` | `fleet_api`, `verify_ro` |
| `auth` | Operadores | Migraciones y semillas | `fleet_api` |
| `agent` | Checkpoints de LangGraph | `agent_rw` | `agent_rw` |

`ingestion` no tiene rol de base de datos. Cada servicio usa su propio rol, con mínimo privilegio y `statement_timeout`; ninguno usa el superusuario.

### 8.2 Modelo entidad-relación

```mermaid
erDiagram
  VEHICLES ||--o{ DEVICES : "tiene"
  VEHICLES ||--|| VEHICLE_STATE : "estado actual"
  VEHICLES ||--o{ STOPS : "registra"
  VEHICLES ||--o{ ALERTS : "genera"
  VEHICLES ||--o{ TELEMETRY_POINTS : "reporta"
  ZONES ||--o{ STOPS : "ocurre en"
  ZONES ||--o{ ALERTS : "ocurre en"
  ZONES |o--o{ VEHICLE_STATE : "zona actual"
  STOPS ||--o| ALERTS : "dispara"

  VEHICLES {
    uuid id PK
    text plate UK
    text alias
    boolean active
  }
  DEVICES {
    uuid id PK
    uuid vehicle_id FK
    timestamptz revoked_at
  }
  ZONES {
    uuid id PK
    text name
    text zone_type "critical, restricted o depot"
    geography area "POLYGON 4326, GiST"
  }
  VEHICLE_STATE {
    uuid vehicle_id PK
    geography last_location
    timestamptz last_seen_at
    timestamptz last_received_at
    text status "moving, stopped u offline"
    timestamptz stopped_since
    uuid current_zone_id FK
  }
  STOPS {
    uuid id PK
    uuid vehicle_id FK
    uuid zone_id FK
    timestamptz started_at
    timestamptz ended_at
  }
  ALERTS {
    uuid id PK
    text alert_type
    uuid vehicle_id FK
    uuid stop_id FK
    timestamptz triggered_at
    text status "open, acknowledged o resolved"
  }
  TELEMETRY_POINTS {
    uuid vehicle_id PK
    timestamptz recorded_at PK
    timestamptz received_at
    uuid event_id
    uuid device_id
    geography location
    real speed_kmh
  }
```

### 8.3 Por qué TimescaleDB solo en `telemetry_points`

Una tabla es hypertable solo si cumple los 5 criterios del ADR-004: sus filas tienen marca de tiempo, solo se insertan (*append-only*), el volumen es alto, se consultan por rango de tiempo y se retienen o comprimen por antigüedad.

| Tabla | ¿Hypertable? | Motivo |
|---|---|---|
| `telemetry.telemetry_points` | ✅ | Cumple los 5 criterios: 86,4 M filas/día, solo inserción y consultas por rango |
| `fleet.vehicle_state` | ❌ | Una fila por vehículo, actualizada constantemente (modelo de lectura) |
| `fleet.alerts` | ❌ | Cambia de estado y su volumen es bajo |
| `fleet.stops` | ❌ (candidata) | Volumen medio; se migra si una medición lo justifica |
| `fleet.vehicles`, `fleet.zones` | ❌ | Datos maestros |

| Configuración de la hypertable | Valor | Justificación |
|---|---|---|
| Clave primaria | `(vehicle_id, recorded_at)` | Deduplicación (`ON CONFLICT`) y consulta de recorrido con la misma clave |
| Intervalo de *chunk* | 6 h | El *chunk* activo (~2,5 GB más índices) cabe en el ~25 % de 16 GB de RAM |
| Compresión | A los 7 días, `segmentby vehicle_id` | Mayor que la ventana offline de 24 h: los datos tardíos caen en *chunks* sin comprimir |
| Retención | 90 días por política (nunca `DELETE`) | Minimización de datos personales |
| Agregado continuo | `vehicle_stats_5m`, retenido 1 año (evolución, no implementado) | Estadísticas sin recorrer el histórico crudo |

### 8.4 Consultas clave

- **Vehículos detenidos en zonas críticas:** `JOIN` parametrizado entre `vehicle_state`, `vehicles` y `zones` sobre el modelo de lectura (≤ 5.000 filas), nunca sobre la hypertable.
- **Zonas por lote:** una sola consulta `ST_Covers` con `unnest` de coordenadas sobre el índice GiST. Si un punto cae en varias zonas, gana la de mayor severidad.
- **Recorrido de un vehículo:** rango acotado (máximo 24 h) sobre la clave primaria, aprovechando la exclusión de *chunks*.

### 8.5 Tópicos de Kafka

| Tópico | Clave | Particiones | Retención | Productor → Consumidor |
|---|---|---|---|---|
| `telemetry.raw.v1` | `vehicle_id` | 12 | 7 días | `ingestion` → `processor` |
| `telemetry.raw.dlq.v1` | `vehicle_id` | 3 | 14 días | `processor` → revisión manual |
| `vehicle.state-changed.v1` | `vehicle_id` | 12 | 3 días | `processor` → `fleet-api` |
| `alerts.v1` | `vehicle_id` | 6 | 30 días | `processor` → `fleet-api` |

El productor usa `acks=all` e idempotencia; el consumidor, `enable.auto.commit=false`. Los tópicos se crean explícitamente (`auto.create.topics.enable=false`).

Detalle: [data-model.md](05-data/data-model.md).

## 9. API y contratos

| Servicio | Endpoint | Autenticación | Notas |
|---|---|---|---|
| `ingestion` | `POST /v1/telemetry/batches` | JWT de dispositivo (`aud=fleet-ingestion`) | Máx. 500 puntos y 1 MB (también tras descomprimir); `202` con aceptados y rechazados; `503` + `Retry-After` si Kafka no está disponible |
| `fleet-api` | `POST /v1/auth/login`, `/logout`, `GET /me` | — / cookie | Argon2id; cookie `HttpOnly`, `Secure`, `SameSite=Strict` |
| `fleet-api` | `GET /v1/vehicles`, `/vehicles/stopped`, `/alerts` | Cookie de sesión | Parámetros validados por tipo y rango (`422`) |
| `fleet-api` | `GET /v1/stream` (SSE) | Cookie de sesión | `snapshot`, `vehicles.updated`, `alert.created`, `heartbeat` |
| `agent` | `POST /v1/chat` (respuesta SSE) | Cookie de sesión + `Origin` | Eventos `tool_call`, `token`, `done`, `error` |
| Todos | `GET /health` | — | Sin datos internos |

**Convenciones:** prefijo `/v1`, fechas ISO 8601 en UTC, errores `application/problem+json` (RFC 9457) sin trazas internas, `X-Request-ID` y `traceparent` propagados.

**Contratos de eventos:** JSON Schema versionado en [`contracts/`](../contracts/README.md), catalogados en `asyncapi.yaml`. Un cambio incompatible crea `vN+1` y nunca modifica `vN`. El lote **no contiene `vehicle_id`** y rechaza campos extra.

Detalle: [api.md](05-data/api.md).

## 10. Seguridad

| Amenaza (STRIDE) | Control principal |
|---|---|
| Suplantación de un vehículo | JWT Ed25519 por dispositivo; `vehicle_id` tomado del token; el contrato rechaza campos extra (`422`) |
| Manipulación | TLS en la nube; validación estricta (`extra="forbid"`, rangos, fechas no futuras) |
| Repudio | `device_id` del token guardado con cada punto; logs de autenticación |
| Fuga de información | Autenticación en todo endpoint salvo `/health` y login; logs sin secretos ni coordenadas |
| Denegación de servicio | Límites de tamaño (también tras descomprimir), de lote y de tasa; `statement_timeout`; Kafka como buffer |
| Elevación de privilegios | `aud` distinto por tipo de token; roles de base de datos con mínimo privilegio; agente de solo lectura |
| Inyección de prompt (directa e indirecta) | Resultados de herramientas tratados como datos; sin herramientas de escritura; evals de inyección |
| XSS vía salida del LLM | Respuesta renderizada sin HTML crudo; CSP |

**Gestión de claves:** hay dos pares Ed25519. La clave privada de dispositivos solo existe en el script de aprovisionamiento; la de sesiones, solo en `fleet-api`. La clave del LLM solo llega al contenedor `agent`. Las contraseñas se guardan con Argon2id.

Cada control **Must** tiene su caso de abuso como prueba. Detalle: [SECURITY.md](04-security/SECURITY.md) y [ADR-017](02-adr/ADR-017-modelo-de-seguridad.md).

## 11. Resiliencia

| Mecanismo | Dónde |
|---|---|
| Timeout explícito en toda llamada de red | Todos los servicios |
| Circuit breaker (abre con 5 fallos consecutivos, 30 s abierto, 1 prueba en semiabierto) | `agent → fleet-api` (3 s) y `agent → LLM` (20 s) |
| Reintentos con backoff, jitter y límite; nunca con el circuito abierto | Clientes HTTP, móvil, procesador |
| Backpressure: si la base de datos falla, se pausa el consumo sin confirmar offsets | `processor` |
| `503` + `Retry-After` cuando Kafka no confirma | `ingestion` |
| DLQ para mensajes venenosos | `processor` |
| Apagado ordenado con `SIGTERM` (termina el lote, persiste y confirma) | Todos |

| Falla | Efecto visible | Qué sigue funcionando |
|---|---|---|
| Sin red en el móvil | El contador de pendientes sube | Captura local |
| Kafka caído | La ingesta responde `503` | Dashboard con el último estado, consultas, agente |
| `processor` caído | El mapa deja de actualizarse | Ingesta (Kafka acumula) |
| Base de datos caída | Procesador en pausa | Ingesta (Kafka acumula); se reanuda sin pérdidas |
| `fleet-api` caída | Mapa sin actualizaciones; breaker del agente abierto | Ingesta y procesamiento |
| LLM caído | El chat muestra "asistente no disponible" | Todo lo demás |

Detalle: [resilience.md](03-architecture/resilience.md).

## 12. Observabilidad

| Nivel | Qué | Prioridad |
|---|---|---|
| Logs | JSON a `stdout` con `service`, `event`, `trace_id`, `vehicle_id`, `event_id`; nunca secretos, coordenadas ni prompts completos | Must |
| Salud | `GET /health` en cada servicio (healthchecks de Compose y del ALB) | Must |
| Trazas | `traceparent` propagado por HTTP y por los headers de Kafka | Must (propagación) |
| Métricas | `/metrics` (Prometheus): lag de Kafka, latencia de punta a punta, puntos por resultado, estado de los breakers, tokens del agente | Should |
| Dashboards | Grafana | Could |

Detalle: [observability.md](09-operations/observability.md).

## 13. Estrategia de pruebas

| Nivel | Qué cubre | Herramienta |
|---|---|---|
| Unitarias | Dominio y casos de uso con *fakes* inyectados y reloj falso; `SyncEngine`; store del dashboard | pytest, Vitest, flutter test |
| Contrato | Modelos frente a `contracts/` y a OpenAPI | jsonschema, AsyncAPI CLI |
| Integración | Adaptadores contra Kafka y TimescaleDB reales; `drift` sobre SQLite real | testcontainers |
| Evals del agente | 10 preguntas doradas (incluye inyección, petición de escritura y dependencia caída) | pytest con LLM falso en CI; modelo real a demanda |
| Carga y caos | 500 vehículos virtuales, 10 % duplicados, 5 % errores, pico de reconexión; caída de servicios | k6, `tools/chaos/run.sh` |
| Verificación posterior | Filas == puntos únicos válidos; ninguna detención con dos alertas; DLQ esperada; ningún punto a nombre de otro vehículo | `make verify-load` |

**Puertas de CI por ruta:**

| Workflow | Verifica |
|---|---|
| `backend-ci` | `ruff`, `mypy --strict`, `import-linter`, pruebas y evals |
| `dashboard-ci` | ESLint, `tsc`, Vitest y build |
| `mobile-ci` | `dart format`, `flutter analyze` y `flutter test` |
| (contratos) | Pruebas de contrato dentro de `backend-ci` y `mobile-ci` |
| `infra-ci` | `terraform fmt`, `validate`, `tflint` y `checkov` |
| `security-ci` | `gitleaks` y `trivy` |

Detalle: [testing-strategy.md](06-testing/testing-strategy.md).

## 14. Despliegue

### 14.1 Local (Docker Compose)

| Pieza | Diseño |
|---|---|
| Arranque | Copiar `.env.example` a `.env`, `make keys` y `make up`. Compose arranca por dependencias saludables: Kafka → creación de tópicos → base de datos → migraciones → servicios → dashboard |
| Imagen del backend | Una sola imagen multi-stage con `uv`, usuario no root, `read_only`, `cap_drop: [ALL]`; cambia el comando por servicio |
| Redes | `backend` (interna: Kafka, base de datos, servicios) y `edge` (entrada) |
| Puertos | Solo en `127.0.0.1`, excepto la ingesta si un teléfono físico debe alcanzarla |
| Secretos | `secrets/` montado por archivo y de solo lectura; `.env` fuera de git |
| Perfiles | `load` (k6 + verificación), `debug` (UI de Kafka), `observability` (Prometheus + Grafana) |

Detalle: [local-environment.md](03-architecture/local-environment.md).

### 14.2 Nube objetivo (AWS, Terraform validado)

```mermaid
flowchart TB
  MOB["App conductor"] --> WAF["AWS WAF"] --> ALB["ALB (HTTPS)"]
  OPS["Navegador"] --> CF["CloudFront + S3"]
  CF -->|"/v1/*"| WAF
  subgraph VPC["VPC, subredes privadas (3 AZ)"]
    ECS["ECS Fargate<br/>ingestion, processor, fleet-api, agent"]
    MSK[("Amazon MSK<br/>TLS + IAM")]
    DB[("EC2 + EBS<br/>TimescaleDB + PostGIS")]
  end
  ALB --> ECS
  ECS --> MSK
  ECS --> DB
  ECS -.-> SM["Secrets Manager + KMS"]
  ECS -.-> CW["CloudWatch"]
```

| Local | AWS | Decisión clave |
|---|---|---|
| Kafka (1 broker) | Amazon MSK (3 brokers) | Mismo protocolo; seguridad por variables (`SASL_SSL` + IAM) |
| Contenedor TimescaleDB | EC2 + EBS autoadministrado | RDS no ofrece TimescaleDB |
| 4 contenedores | ECS Fargate, misma imagen en ECR | El procesador escala por lag, hasta 12 instancias (una por partición) |
| `.env` | Secrets Manager + KMS | Secretos fuera del estado de Terraform |
| nginx (SPA + proxy de `/v1/*`) | CloudFront + S3, que reenvía `/v1/*` al ALB | Un solo dominio: mismo origen, cookie `SameSite=Strict` y sin CORS |

Detalle: [cloud.md](03-architecture/cloud.md) e [`infra/terraform/README.md`](../infra/terraform/README.md).

## 15. Arquitectura agéntica: cómo se construye con IA

> Esta sección trata de **cómo se desarrolla** el sistema con un asistente de programación (Claude Code). El asistente de IA que forma parte del producto está en la sección [7.7](#77-agente-operativo).

La IA escribe código muy rápido, pero no recuerda nada entre sesiones y no conoce el negocio. Por eso el proyecto la rodea de un sistema de trabajo: le da las reglas por escrito, revisa automáticamente todo lo que produce y convierte cada error que aparece en una regla nueva. **La IA propone, las personas deciden y las herramientas verifican.**

```mermaid
flowchart LR
  CTX["1. Contexto escrito<br/>reglas, decisiones, glosario"] --> AI["2. La IA<br/>planea y escribe"]
  AI --> HK["3. Controles inmediatos<br/>en cada edición"]
  HK --> REV["4. Revisores<br/>especializados"]
  REV --> CI["5. Verificación<br/>automática"]
  CI --> H["6. Revisión<br/>de una persona"]
  H -->|"error encontrado"| LOG["7. Registro<br/>de auditoría"]
  LOG -->|"nueva regla"| CTX
```

### 15.1 Las piezas

| Pieza | Qué es | Para qué sirve |
|---|---|---|
| Contexto escrito | `CLAUDE.md` (general y por componente), ADRs, glosario y guías de diseño | La IA conoce las reglas y las decisiones antes de escribir una línea |
| Specs y changes (OpenSpec) | `openspec/`: `config.yaml` con el contexto y las reglas, `changes/` con cada funcionalidad en curso y `specs/` con lo ya implementado | Cada funcionalidad se planea por escrito (por qué, qué cambia, requisitos con escenarios y tareas) antes de escribir código |
| Comandos | `/openspec-propose`, `/openspec-apply-change`, `/openspec-archive-change`, `/review`, `/audit-entry` | El mismo flujo siempre: proponer, implementar, revisar, archivar y registrar |
| Controles inmediatos (*hooks*) | Scripts que se ejecutan en cada edición | Impiden tocar `.env`, claves, lockfiles y migraciones existentes; formatean y revisan el estilo al instante; la IA no puede hacer `git push` ni leer secretos |
| Revisores especializados (subagentes) | `architecture-guardian`, `streaming-resilience-reviewer`, `security-reviewer` | Revisan el cambio con una mirada limpia, sin el sesgo de quien lo escribió |
| Verificación automática | CI, `make check`, `import-linter`, `mypy --strict`, pruebas, `checkov`, `gitleaks`, `trivy` | Comprueba el resultado sin depender de lo que la IA diga |
| Registro de auditoría | [`docs/ai-audit/LOG.md`](ai-audit/LOG.md) | Memoria de los errores encontrados y del origen de cada regla |

### 15.2 Ciclo de cada funcionalidad

1. **Proponer:** con `/openspec-propose`, la IA escribe el change sin código (por qué, qué cambia, requisitos con escenarios, diseño y tareas pequeñas con su prueba) y una persona lo aprueba.
2. **Implementar:** con `/openspec-apply-change`, una tarea a la vez, de menos de 300 líneas, con la prueba primero.
3. **Verificar:** se ejecutan las verificaciones del componente y `openspec validate`, y se muestra su resultado.
4. **Revisar:** `/review` llama a los revisores y junta los hallazgos en una tabla por severidad.
5. **Corregir:** la IA propone el arreglo y una persona lo aprueba.
6. **Registrar:** si el error revela un patrón de la IA, se registra con `/audit-entry` y se vuelve regla.
7. **Archivar:** con `/openspec-archive-change`, las specs del change pasan a formar parte de la descripción oficial del sistema.
8. **Integrar:** una persona aprueba **un solo commit** con el código, el change archivado y las specs, ligado a sus requisitos.

### 15.3 De un error a una regla: ejemplos del registro

| Qué propuso la IA | Por qué estaba mal | Cómo quedó |
|---|---|---|
| Una sola clave compartida para todos los teléfonos (AUD-003) | Un teléfono robado comprometía toda la flota | Credencial propia por teléfono; el vehículo sale de la credencial |
| Enviar al navegador cada cambio, uno por uno (AUD-004) | A 1.000 cambios por segundo, el navegador se congela | Un mensaje por segundo con los cambios agrupados |
| Organizar el historial por bloques de 1 día "porque es lo habitual" (AUD-001) | El bloque activo no cabía en memoria | Bloques de 6 horas, con el cálculo escrito; regla: toda cifra se justifica |
| Zonas de disponibilidad de AWS consultadas al vuelo (AUD-002) | La infraestructura podía cambiar sola | Zonas fijadas en variables; lo detecta `checkov` |
| Decidir "sin señal" con la hora del teléfono (AUD-007) | El reloj del teléfono puede estar mal | Se usa la hora en que llegó el dato al servidor |

### 15.4 Qué no se delega en la IA

- Las decisiones de arquitectura y su aprobación.
- Añadir dependencias nuevas.
- La aceptación final de cada cambio: si quien lo integra no puede explicarlo, no está terminado.
- Cualquier acción fuera del repositorio: publicar, desplegar o hacer push.

Detalle: [ai-development-workflow.md](10-ai-workflow/ai-development-workflow.md) y [registro de auditoría](ai-audit/LOG.md).

## 16. Riesgos y compromisos

| Riesgo o compromiso | Impacto | Mitigación |
|---|---|---|
| Base de datos compartida como punto único de falla | Alto | Kafka como buffer, backpressure, breakers, degradación controlada; réplica en la nube |
| Python limita la CPU del procesador | Medio | Lotes, PostGIS para el cálculo espacial, escalado horizontal por partición; criterio de salida a Go solo para el procesador |
| El agente inventa datos | Alto | Herramientas tipadas de solo lectura, evals, "si no hay datos, dilo" |
| Alertas falsas por datos tardíos | Medio | Separación entre hora del evento y hora de recepción; solo los puntos en vivo generan alertas en vivo |
| Dos lecturas del mismo vehículo en el mismo instante exacto se tratan como una | Bajo | Consecuencia aceptada de la clave primaria `(vehicle_id, recorded_at)` |
| Límites de tasa y breakers en memoria, no compartidos entre instancias | Bajo | Aceptable para el MVP; en la nube, WAF con límite de tasa |
| Ubicación solo en primer plano | Medio | Documentado como evolución |
| Volúmenes locales sin cifrar y tráfico interno sin TLS en local | Bajo | Red de Docker aislada; cifrado completo en la nube (KMS, TLS) |

## 17. Evolución

- Captura de ubicación en segundo plano (servicio en primer plano en Android; modos de fondo en iOS).
- Gateway de tiempo real separado de `fleet-api` y gateway de LLM si aparecen más consumidores.
- `fleet.stops` como hypertable si el volumen lo justifica.
- Despliegue real en AWS con autoescalado, réplica de base de datos, pgBackRest, WAF y observabilidad administrada.
- Proveedor de identidad con MFA y rotación automática de claves.
- MQTT como protocolo alternativo si aparece hardware telemático.

## 18. Referencias

| Tema | Documento |
|---|---|
| Problema, requisitos y glosario | [problem-statement.md](01-problem/problem-statement.md) · [requirements.md](01-problem/requirements.md) · [glossary.md](01-problem/glossary.md) |
| Decisiones | [Índice de ADRs](02-adr/README.md) |
| Arquitectura y dominio | [architecture/README.md](03-architecture/README.md) · [domain-design.md](03-architecture/domain-design.md) · [backend-guidelines.md](03-architecture/backend-guidelines.md) · [flows.md](03-architecture/flows.md) |
| Resiliencia y entornos | [resilience.md](03-architecture/resilience.md) · [local-environment.md](03-architecture/local-environment.md) · [cloud.md](03-architecture/cloud.md) |
| Datos y API | [data-model.md](05-data/data-model.md) · [stream-processing.md](05-data/stream-processing.md) · [api.md](05-data/api.md) · [contratos](../contracts/README.md) |
| Seguridad | [SECURITY.md](04-security/SECURITY.md) |
| Pruebas | [testing-strategy.md](06-testing/testing-strategy.md) |
| Móvil | [offline-first.md](07-mobile/offline-first.md) · [mobile-cicd.md](07-mobile/mobile-cicd.md) |
| Agente | [agent-design.md](08-agent/agent-design.md) |
| Desarrollo con IA | [ai-development-workflow.md](10-ai-workflow/ai-development-workflow.md) · [ai-audit/LOG.md](ai-audit/LOG.md) |
| Operación | [observability.md](09-operations/observability.md) |
