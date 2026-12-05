# Arquitectura

> Vista general de la solución. Las decisiones están justificadas en los [ADRs](../02-adr/README.md); los detalles, en los documentos enlazados.

## 1. Estilo arquitectónico

- **Microservicios orientados a eventos** comunicados por Kafka (ADR-003) y, en un solo punto, por HTTP con circuit breaker (`agent → fleet-api`).
- **CQRS ligero:** el camino de escritura (`ingestion → Kafka → processor`) está separado del de lectura (`fleet-api`, `agent`). El modelo de lectura es la tabla `vehicle_state`, no la hypertable.
- **Clean Architecture (hexagonal) dentro de cada servicio**, verificada con `import-linter` (sección 5).
- **Un proyecto Python, cuatro procesos** (MVP): misma imagen, distinto comando. Son servicios independientes en ejecución; solo comparten el andamiaje y `fleet.shared`.

## 2. Contexto (C4, nivel 1)

```mermaid
flowchart TB
  DRV(["Conductor"])
  OPS(["Operador"])
  EVAL(["Equipo técnico / QA"])

  subgraph SYS["Fleet Monitor"]
    CORE["Plataforma de monitoreo de flota"]
  end

  LLM[["Proveedor LLM<br/>(Claude por defecto)"]]
  TILES[["Proveedor de teselas<br/>(OpenStreetMap en la demo)"]]

  DRV -->|"posición vía app móvil"| CORE
  OPS -->|"mapa, alertas, chat"| CORE
  EVAL -->|"carga y caos con k6"| CORE
  CORE -->|"preguntas + herramientas"| LLM
  OPS -.->|"teselas del mapa"| TILES
```

## 3. Contenedores (C4, nivel 2), ejecución local

```mermaid
flowchart LR
  subgraph Clients["Clientes"]
    APP["App conductor<br/>Flutter + SQLite (drift)"]
    K6["k6<br/>simulador / carga / caos"]
    BROWSER["Navegador del operador"]
  end

  subgraph Compose["Docker Compose"]
    NGINX["dashboard<br/>nginx: SPA + proxy /v1"]
    ING["ingestion<br/>FastAPI :8001"]
    KAFKA[("kafka<br/>KRaft")]
    PROC["processor<br/>consumidor Kafka + sweeper"]
    DB[("db<br/>PostgreSQL + TimescaleDB + PostGIS")]
    API["fleet-api<br/>FastAPI: REST + SSE + login"]
    AG["agent<br/>FastAPI + LangGraph"]
  end

  LLM[["LLM"]]

  APP -->|"POST /v1/telemetry/batches<br/>JWT dispositivo"| ING
  K6 -->|"igual que el móvil"| ING
  ING -->|"telemetry.raw.v1"| KAFKA
  KAFKA -->|"telemetry.raw.v1"| PROC
  PROC -->|"histórico + estado + alertas"| DB
  PROC -->|"vehicle.state-changed.v1<br/>alerts.v1<br/>telemetry.raw.dlq.v1"| KAFKA
  KAFKA -->|"state-changed, alerts"| API
  API -->|"solo lectura + auth"| DB
  BROWSER -->|":8080"| NGINX
  NGINX -->|"/v1/* (SSE, REST)"| API
  NGINX -->|"/v1/chat"| AG
  AG -->|"HTTP + timeout + circuit breaker<br/>(token del operador)"| API
  AG -->|"timeout + circuit breaker"| LLM
  AG -->|"checkpoints"| DB
```

Topología, puertos y secretos de cada contenedor: [local-environment.md](local-environment.md). Equivalente en AWS: [cloud.md](cloud.md).

## 4. Responsabilidades

| Servicio | Hace | No hace |
|---|---|---|
| `ingestion` | Verifica el JWT del dispositivo, valida el lote contra el contrato, aplica límites, publica en Kafka con clave `vehicle_id`, responde aceptados y rechazados | Acceder a la base de datos; reglas de negocio |
| `processor` | Persiste el histórico sin duplicados, actualiza `vehicle_state`, detecta detenciones y zonas, emite eventos y alertas, envía inválidos a la DLQ; *sweeper* periódico para `offline` y detenciones prolongadas | Exponer API de negocio |
| `fleet-api` | Login de operadores, consultas REST tipadas, SSE con agregación por segundo | Escribir telemetría ni estado |
| `agent` | Interpretar preguntas con LangGraph y responder con herramientas de solo lectura que llaman a `fleet-api` | Acceder a las tablas de la flota; ejecutar SQL; escribir |
| `dashboard` (nginx) | Servir la SPA, hacer de proxy inverso en el mismo origen, añadir cabeceras de seguridad | Lógica de negocio |

## 5. Componentes (C4, nivel 3): estructura interna de cada servicio

```mermaid
flowchart TB
  subgraph Module["fleet.&lt;servicio&gt;"]
    IF["interfaces<br/>routers FastAPI, consumidores Kafka,<br/>schemas Pydantic, auth"]
    INF["infrastructure<br/>asyncpg, cliente Kafka, httpx,<br/>breakers, LangGraph, SDK LLM"]
    APPL["application<br/>casos de uso + puertos (Protocol)"]
    DOM["domain<br/>entidades, value objects, reglas puras"]
    BOOT["bootstrap.py<br/>composition root"]
  end
  SH["fleet.shared<br/>config, logging, resiliencia, reloj, seguridad"]

  BOOT --> IF & INF
  IF --> APPL
  INF --> APPL
  APPL --> DOM
  IF & INF & APPL -.-> SH
```

**Regla de dependencia** (verificada con `import-linter` en CI):
- `domain` no importa nada externo (ni FastAPI, ni Pydantic, ni drivers, ni LangGraph).
- `application` solo depende de `domain` y define **puertos** (`typing.Protocol`).
- `infrastructure` e `interfaces` implementan o usan los puertos; no se importan entre sí.
- Un servicio nunca importa a otro servicio; solo comparten `fleet.shared`.
- Solo `agent/infrastructure/agent_runtime` importa LangGraph y solo `agent/infrastructure/llm` importa SDKs de proveedores (ADR-007, ADR-008).

Ejemplos de piezas por servicio:

| Servicio | domain | application (casos de uso y puertos) | infrastructure |
|---|---|---|---|
| ingestion | `TelemetryPoint`, reglas de validación de negocio | `AcceptTelemetryBatch`; `EventPublisher` | Productor Kafka |
| processor | Agregado `VehicleTracking`, `StopDetectionRules`, `AlertPolicy`, value objects | `ProcessTelemetryBatch`, `SweepVehicleStates`; `VehicleTrackingRepository`, `TelemetryHistory`, `ZoneLocator`, `DomainEventPublisher`, `Clock` | asyncpg, consumidor/productor Kafka, consulta PostGIS por lote |
| fleet-api | `Principal`, `VehicleView` | `FindStoppedVehicles`, `GetVehicleTrack`, `Login`; `FleetReadRepository`, `PasswordHasher`, `TokenIssuer` | asyncpg, consumidor Kafka para SSE, Argon2, JWT |
| agent | `Question`, `AgentEvent` | `AnswerFleetQuestion`; `AgentRuntime`, `FleetQueryPort` | LangGraph, fábrica de modelos, cliente HTTP con breaker |

El modelo de dominio (bounded contexts, agregado `VehicleTracking`, invariantes, eventos de dominio) y la aplicación de SOLID están en [domain-design.md](domain-design.md).

## 6. Atributos de calidad y tácticas

| Atributo | Táctica | Dónde |
|---|---|---|
| Escalabilidad de ingesta | Lotes, ingesta sin estado, Kafka como buffer, 12 particiones | ADR-003, ADR-011 |
| Rendimiento de escritura | Hypertable con *chunks* de 6 h, inserción por lotes, compresión a los 7 días | ADR-004, [data-model.md](../05-data/data-model.md) |
| Corrección | Idempotencia de punta a punta, commit tras persistir, estado monótono por hora del evento | [stream-processing.md](../05-data/stream-processing.md) |
| Disponibilidad | Circuit breakers, timeouts, degradación controlada, DLQ, backpressure | [resilience.md](resilience.md) |
| Latencia percibida | SSE con agregación por segundo y snapshot inicial | ADR-006 |
| Seguridad | JWT Ed25519, BOLA por diseño, límites de consumo, mismo origen | ADR-017, [SECURITY.md](../04-security/SECURITY.md) |
| Mantenibilidad | Clean Architecture verificada, contratos compartidos | ADR-012, sección 5 |
| Portabilidad | Protocolos estándar (Kafka, Postgres, OpenTelemetry), LLM por configuración | ADR-008, ADR-015 |
| Operación offline | Cola local con *write-ahead* en el móvil | [offline-first.md](../07-mobile/offline-first.md) |

## 7. Arquitectura objetivo frente al MVP entregado

| Aspecto | Objetivo | MVP |
|---|---|---|
| Despliegue | AWS: MSK, ECS Fargate, EC2 con TimescaleDB | Docker Compose; Terraform validado sin desplegar |
| Servicios | Proyectos y pipelines independientes | Un proyecto, cuatro procesos |
| Gateway de tiempo real | Servicio separado | Dentro de `fleet-api` |
| Observabilidad | Prometheus, Grafana y trazas administradas | Logs JSON, `/health`, `traceparent`; métricas Should |
| Autenticación | Proveedor de identidad, MFA, rotación de claves | JWT Ed25519 propio, operadores semilla |
| Móvil | Captura en segundo plano | Primer plano |
