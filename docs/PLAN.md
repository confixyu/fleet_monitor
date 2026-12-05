# Plan de trabajo: MVP de monitoreo de flota con IA

> 📌 **Documento de planeación.** La documentación formal de la solución está en [`docs/README.md`](README.md). Si este plan y un documento formal difieren, manda el documento formal (o el ADR).

> **Documento vivo.** Lo vamos a ir cerrando paso a paso. Nada de código de producción hasta terminar los pasos 1 a 5.
> Los *spikes* (pruebas de concepto desechables para validar una duda técnica) sí se permiten, pero se borran.

**Leyenda**

| Símbolo | Significado |
|---|---|
| ✅ | Decidido |
| 🟡 | Propuesta: hay que validarla y registrarla en un ADR |
| ❓ | Pregunta que debes responder **tú** (no la IA) |
| 🤖 | Cómo usar la IA en este punto |
| ⚠️ | Riesgo o error típico de la IA en este punto |

---

## ⏱️ Plan ajustado a 12 horas (vigente)

> El resto del documento describe la **arquitectura objetivo**. Esta sección define **qué se entrega en 12 horas**. En el README se presentan ambas: "esto es lo que construí, y así evoluciona".

### Principio de recorte

Se recorta todo lo que **no evalúan los criterios** y se protege lo que sí:

| Criterio del reto | Se protege |
|---|---|
| Arquitectura agéntica | `CLAUDE.md` (raíz + por componente), 3 subagentes, 3 comandos, hooks, `import-linter`, CI, **audit log con 3–5 entradas reales** |
| Manejo de datos | Kafka con clave por vehículo y commit tras persistir, hypertable justificada, datos tardíos |
| Mobile & Edge | Cola SQLite + sync por lotes idempotente, GitHub Actions + Fastlane |
| Seguridad (transversal) | Autenticación en todo endpoint, BOLA, límites de consumo, secretos por contenedor, escáneres en CI (ADR-017) |
| Infraestructura, caos y testing | Script k6 (cientos de vehículos, 10 % duplicados, 5 % errores) **con verificación en la base de datos**, `docker compose` con un comando (`make up`), Terraform mínimo validado en CI sin desplegar + arquitectura de nube documentada |

### Seguridad transversal (ADR-017, `docs/04-security/SECURITY.md`)

La seguridad no es un bloque aparte: cada bloque entrega sus controles **Must** con su prueba de abuso.

| Bloque | Controles que entrega |
|---|---|
| 2. Entorno | `make keys`, `gitleaks` (pre-commit + CI), `trivy`, Dependabot, compose con puertos en `127.0.0.1` y secretos por contenedor, imágenes no root |
| 3. Walking skeleton | JWT de dispositivo (B1, B2), validación y límites de cuerpo y lote (B3, B4), errores genéricos (B5), roles de base de datos (D2, D3) |
| 4. Dominio | Logs sin coordenadas (D5) |
| 5. Agente | Login + cookie (B8), CORS (B7), herramientas de solo lectura y límites (A1–A4), render seguro (A5, F1, F2) |
| 6. Caos y carga | Tokens inválidos y BOLA dentro del 5 % de errores de k6 |
| 7–8. Móvil | Almacenamiento seguro, cleartext solo en `dev`, `allowBackup=false`, borrado tras sync, release ofuscado (M1–M5) |
| 10. Auditoría | Pasada completa de `security-reviewer` contra SECURITY.md |

**Si el tiempo aprieta, se recorta en este orden** (nunca los Must): M6 SQLCipher → B11 token de servicio → F3 CSP → B10 revocación → B9 límites de tasa de ingesta.

### Ajuste de arquitectura: un proyecto Python, cuatro procesos

En vez de 5 proyectos independientes (5 `pyproject`, 5 `Dockerfile`, 5 configuraciones de CI), **un solo proyecto Python `services/backend` con 4 módulos**, cada uno con sus capas de Clean Architecture y desplegado como **proceso separado** (misma imagen, distinto comando en `docker compose`):

| Proceso | Módulo | Se comunica por |
|---|---|---|
| `ingestion` | `fleet.ingestion` | HTTP de entrada → Kafka |
| `processor` | `fleet.processor` | Kafka → TimescaleDB → Kafka |
| `fleet-api` | `fleet.fleet_api` (Query API + gateway SSE fusionados) | HTTP + SSE |
| `agent` | `fleet.agent` | HTTP → `fleet-api` (**circuit breaker**) y → LLM (**circuit breaker**) |

`import-linter` prohíbe que un módulo importe a otro (solo pueden compartir `fleet.shared`). Siguen siendo servicios independientes en ejecución; solo se ahorra el andamiaje.

### MoSCoW

| Prioridad | Alcance |
|---|---|
| **Must** | Ingesta → Kafka → processor → hypertable · `vehicle_state` + zonas + detenciones + alerta en zona crítica · agente LangGraph con 3 herramientas que responde la pregunta del reto · 2 circuit breakers · dashboard: mapa + alertas + chat por SSE · app Flutter con cola SQLite y sync por lotes · GitHub Actions + Fastlane · **k6: cientos de vehículos + 10 % duplicados + 5 % errores + script de verificación** · **`docker compose` completo (`make up`)** · **Terraform mínimo validado en CI (`fmt`, `validate`, `tflint`, `checkov`), sin `apply`** · `CLAUDE.md` + subagentes + hooks + `import-linter` + audit log · README |
| **Should** | Script de caos de infraestructura (detener `fleet-api` y Kafka durante la carga para ver los breakers) · manejo de datos tardíos · DLQ · compresión y retención · pruebas unitarias del dominio y del motor de sync · *fallback* de LLM por configuración · 5 preguntas de eval |
| **Could** | Prometheus/Grafana · OpenTelemetry · evals con varios proveedores · agregados continuos en la UI · JWT |
| **Won't** (documentado como siguiente paso) | Ubicación en segundo plano en el móvil · MQTT · despliegue en la nube (solo documentado) · Schema Registry · editor de geocercas · multi-tenant |

### Agenda (12 h con margen, revisada con caos, carga e IaC)

| Bloque | Horas | Entregable | Punto de control |
|---|---|---|---|
| 1. Cierre de planeación | 0:00–0:30 | Glosario corto, ADRs restantes (borradores rápidos con IA) | |
| 2. Entorno agéntico + Compose | 0:30–1:15 | Repo, `CLAUDE.md`, subagentes, hooks, CI base, `docker compose` (Kafka, Timescale, init de tópicos y migraciones) | |
| 3. Walking skeleton | 1:15–3:15 | **k6 básico (hace de simulador desde el inicio)** → ingestion → Kafka → processor → hypertable → SSE → mapa | **3:15: si no funciona de punta a punta, se recorta más** |
| 4. Dominio de flota | 3:15–4:30 | Estado, zonas, detenciones, alertas, datos tardíos | |
| 5. Agente + resiliencia | 4:30–5:45 | LangGraph + herramientas + 2 breakers + chat | |
| 6. Caos y carga | 5:45–6:30 | k6 con 10 % duplicados y 5 % errores, `verify` contra la base de datos, script de caos de contenedores | **6:30: backend congelado** |
| 7. Móvil offline-first | 6:30–8:15 | Flutter: cola `drift`, motor de sync, contador de pendientes | |
| 8. CI/CD móvil | 8:15–8:45 | `mobile-ci.yml`, `mobile-release.yml`, `Fastfile` | |
| 9. IaC | 8:45–9:15 | Terraform **ya generado**: primera ejecución de `infra-ci`, corregir lo que falle (`fmt`, `validate`, `tflint`) y registrar los hallazgos en el audit log | |
| 10. Auditoría | 9:15–10:30 | Subagentes, correcciones, pruebas en verde, audit log | |
| 11. Entrega | 10:30–11:30 | README, resultados de k6, guion o video de demo | |
| Margen | 11:30–12:00 | Imprevistos | |

### Paralelizar con IA (con cuidado)

Cuando los contratos estén congelados (formato del lote de telemetría, endpoints, puertos y variables de entorno), **el bloque 7 (móvil) puede avanzar en paralelo**: no depende del código del backend, solo de los contratos con otra sesión de IA en su propio *worktree* de git, mientras tú sigues con el backend. La condición: tú revisas todo lo que entra a la rama principal. Paralelizar sin revisión produce código que nadie entiende.

---

## Índice

0. [Cómo trabajar bien con IA (la base de todo)](#0-cómo-trabajar-bien-con-ia)
1. [Paso 1: Entender el problema](#paso-1-entender-el-problema)
2. [Paso 2: Decisiones tecnológicas (ADRs)](#paso-2-decisiones-tecnológicas-adrs)
3. [Paso 3: Arquitectura](#paso-3-arquitectura)
4. [Paso 4: Datos y contratos](#paso-4-datos-y-contratos)
5. [Paso 5: Entorno de desarrollo agéntico (reglas, subagentes, hooks, harness)](#paso-5-entorno-de-desarrollo-agéntico)
6. [Paso 6: Walking skeleton](#paso-6-walking-skeleton)
7. [Paso 7: Slices incrementales](#paso-7-slices-incrementales)
8. [Lo que le faltaba a tu plan](#8-lo-que-le-faltaba-a-tu-plan)
9. [Estructura del repositorio](#9-estructura-del-repositorio-propuesta)

---

## 0. Cómo trabajar bien con IA

### 0.1 Principios

1. **La IA es un desarrollador muy rápido, sin memoria y sin criterio propio sobre tu negocio.** Todo lo que no esté escrito (en el prompt o en el repo) no existe para ella. Por eso **el contexto es el producto**: los documentos de `docs/` y las reglas de `CLAUDE.md` valen más que cualquier prompt ingenioso.
2. **Especificación antes que código.** Problema → requisitos → decisiones → arquitectura → contratos → plan → código. Si le pides código a la IA sin los pasos previos, ella *inventa* esas decisiones por ti, en silencio y de forma inconsistente.
3. **Las decisiones las tomas tú; la IA propone alternativas.** Pídele siempre 2 o 3 opciones con *trade-offs*, nunca "la mejor".
4. **Pasos pequeños y verificables.** Una tarea = un cambio revisable (idealmente < 300 líneas) con su prueba.
5. **La IA propone, el *harness* verifica.** Linters, tipado estricto, pruebas, reglas de arquitectura automatizadas y CI. Nada de lo que diga la IA ("ya lo probé", "esto funciona") cuenta como verificación.
6. **Cada error de la IA se convierte en una regla.** Si detectas un error, lo corriges, lo registras en el *audit log* (sección 5.5) y añades una regla a `CLAUDE.md` para que no se repita. **Esto es exactamente lo que evalúa el criterio "auditar y refactorizar el código generado por la IA".**

### 0.2 El ciclo de trabajo (para cada funcionalidad)

```mermaid
flowchart LR
  A[Explorar<br/>leer docs y código] --> B[Especificar<br/>criterios de aceptación]
  B --> C[Planear<br/>tareas pequeñas]
  C --> D[Implementar<br/>test primero]
  D --> E[Verificar<br/>harness: lint, tipos, tests]
  E --> F[Revisar<br/>subagentes + tú]
  F --> G[Registrar<br/>ADR / audit log / reglas]
  G --> H[Commit pequeño]
  E -- falla --> D
  F -- hallazgos --> D
```

| Fase | Quién manda | 🤖 Ejemplo de instrucción |
|---|---|---|
| Explorar | IA lee, tú validas | "Lee `docs/` y resume en 10 líneas qué entiendes del problema. No propongas soluciones." |
| Especificar | Tú | "Escribe criterios de aceptación en Gherkin para esta historia. Señala ambigüedades." |
| Planear | IA propone, tú apruebas | "Haz un plan en tareas de menos de 300 líneas, cada una con su prueba. No escribas código." |
| Implementar | IA | "Implementa la tarea 2 del plan. Primero la prueba que falla, luego el código." |
| Verificar | Harness | (automático: hooks + CI) |
| Revisar | Subagentes + tú | "Usa el subagente `architecture-guardian` sobre el diff actual." |
| Registrar | Tú (la IA redacta) | "Redacta la entrada AUD-00X del audit log con este hallazgo." |

### 0.3 Antipatrones que vamos a evitar

- "Hazme todo el backend": genera miles de líneas imposibles de auditar.
- Aceptar código sin leerlo porque "pasa las pruebas" (la IA también escribe las pruebas, y a veces prueba sus propios *mocks*).
- Sesiones eternas: el contexto se degrada. Mejor una sesión por tarea, que lea los documentos al empezar.
- Dejar que la IA elija librerías sin verificar que existan, estén mantenidas y que la API que usa sea real.
- Corregir el código a mano sin actualizar las reglas: el mismo error volverá mañana.

---

## Hoja de ruta

| Paso | Objetivo | Entregable | ¿Código? |
|---|---|---|---|
| 1 | Entender el problema | `docs/01-problem/*` | No |
| 2 | Decidir tecnologías | `docs/02-adr/ADR-*.md` | Spikes desechables |
| 3 | Diseñar arquitectura | `docs/03-architecture/*` (C4 + secuencias) | No |
| 4 | Diseñar datos y contratos | Esquemas SQL, JSON Schema, AsyncAPI, OpenAPI | No |
| 5 | Montar el entorno agéntico | `CLAUDE.md`, subagentes, hooks, CI base | Solo configuración |
| 6 | Walking skeleton | Flujo de punta a punta mínimo | Sí |
| 7 | Slices incrementales | Funcionalidades completas, una a una | Sí |

---

## Paso 1: Entender el problema

**Objetivo:** que tú (y la IA) entiendan **qué** se resuelve y **para quién**, con números, antes de hablar de **cómo**.

### 1.1 Enunciado reformulado

Una empresa con miles de vehículos necesita ver **dónde está cada vehículo y en qué estado (en movimiento, detenido, sin señal) casi en tiempo real**, recibir **alertas** cuando algo anómalo ocurre (por ejemplo, detenciones largas en zonas críticas) y **consultar en lenguaje natural** el estado de la flota. Los conductores trabajan en zonas con mala cobertura, así que la app **no puede perder datos** cuando no hay red.

### 1.2 Actores

| Actor | Qué necesita |
|---|---|
| Conductor | Una app que reporte su posición sin que tenga que hacer nada, aunque no haya red, y que no le agote la batería. |
| Operador / despachador | Mapa en vivo, alertas inmediatas, preguntas rápidas en lenguaje natural. |
| Administrador | Configurar zonas (geocercas), vehículos y conductores. *(🟡 fuera del MVP: se cargan con datos semilla)* |

### 1.3 Glosario (lenguaje ubicuo)

Este glosario va a `docs/01-problem/glossary.md` y **la IA debe usar exactamente estos términos en el código** (nombres de clases, tablas, tópicos).

| Término | Definición | En código |
|---|---|---|
| Vehículo | Unidad de la flota, identificada por placa | `Vehicle` |
| Dispositivo | Teléfono con la app instalada y asociado a un vehículo | `Device` |
| Punto de telemetría | Lectura con posición, velocidad, rumbo, precisión y hora del dispositivo | `TelemetryPoint` |
| Lote | Conjunto de puntos enviados en una sola petición | `TelemetryBatch` |
| Estado actual | Última situación conocida de un vehículo | `VehicleState` |
| Detención | Período en que el vehículo no se desplaza más de X m durante Y s | `Stop` |
| Zona / Geocerca | Polígono geográfico con un tipo | `Zone` |
| Zona crítica | Zona donde una detención prolongada genera alerta | `ZoneType.CRITICAL` |
| Alerta | Evento que requiere atención del operador | `Alert` |
| Hora del evento | Cuándo ocurrió la lectura (reloj del dispositivo) | `recorded_at` |
| Hora de recepción | Cuándo llegó al servidor | `received_at` |

❓ **Define tú:** ¿qué es exactamente "detenido"? (🟡 propuesta: velocidad < 3 km/h y desplazamiento < 30 m durante más de 60 s). ¿Y "sin señal"? (🟡 propuesta: sin puntos durante más de 5 min).

### 1.4 Historias de usuario clave (con criterios de aceptación)

Escribe 6 a 10 historias. La más importante, en Gherkin:

```gherkin
Característica: Detección de detenciones prolongadas en zonas críticas

  Escenario: Vehículo detenido más de 20 minutos en zona crítica
    Dado que el vehículo "ABC123" está dentro de la zona crítica "Puerto Norte"
    Y su velocidad es menor a 3 km/h desde hace 21 minutos (hora del evento)
    Cuando el procesador recibe un nuevo punto de "ABC123"
    Entonces se emite una alerta "PROLONGED_STOP_IN_CRITICAL_ZONE"
    Y el dashboard la muestra en menos de 3 segundos
    Y el agente responde a "¿Qué vehículos llevan detenidos más de 20 minutos en zonas críticas?" incluyendo "ABC123"

  Escenario: Datos tardíos de un dispositivo que estuvo offline
    Dado que "XYZ789" estuvo sin red 40 minutos y estuvo detenido en zona crítica
    Cuando sincroniza su lote al reconectar
    Entonces los puntos se guardan en el histórico
    Pero NO se dispara una alerta en vivo como si estuviera ocurriendo ahora
    Y el estado actual refleja su posición más reciente, no la más antigua
```

> 💡 El segundo escenario es el más importante del reto: conecta **offline-first** con **procesamiento de streams** (hora del evento frente a hora de procesamiento). Casi nadie lo contempla, y la IA no lo hará por su cuenta.

### 1.5 Requisitos no funcionales, con números

| Requisito | 🟡 Propuesta | ❓ |
|---|---|---|
| Escala | 5.000 vehículos activos, 1 punto cada 5 s | ¿Cuánto quieres demostrar? |
| Latencia de punta a punta (punto → mapa) | p95 < 3 s con red | |
| Tolerancia offline | Hasta 24 h sin red sin perder puntos | |
| Retención | Puntos crudos 90 días; agregados 1 año | |
| Disponibilidad | Si cae el agente o el LLM, el mapa y las alertas siguen funcionando | |
| Entrega de datos | *At-least-once* + idempotencia = efecto *exactly-once* | |

### 1.6 Cálculo rápido de capacidad (*back-of-the-envelope*)

Este ejercicio justifica la base de datos y el bus de eventos con números, no con opiniones:

```
5.000 vehículos / 5 s           = 1.000 puntos/s (sostenido)
Picos (reconexión masiva tras caída de red) ≈ 10x  → 10.000 puntos/s durante minutos
1.000 puntos/s × 86.400 s        = 86,4 millones de filas/día
~120 bytes/fila                  ≈ 10 GB/día sin comprimir
Con compresión columnar (~10x)   ≈ 1 GB/día  → 90 días ≈ 90 GB
```

Conclusiones que salen de aquí:
- Una base relacional sin particionado sufriría con índices de miles de millones de filas → **serie de tiempo con particionado automático y compresión**.
- Los picos de reconexión obligan a **desacoplar ingesta de procesamiento** → **bus de eventos (Kafka)** como amortiguador.
- No se puede insertar fila por fila → **escritura por lotes** en el procesador.

### 1.7 Supuestos y fuera de alcance

- Fuera: facturación, gestión de rutas, mantenimiento de vehículos, multi-empresa (*multi-tenant*).
- Supuesto: el teléfono del conductor es el dispositivo GPS (no hay hardware telemático dedicado).
- Supuesto: las zonas críticas se cargan como datos semilla (no hay editor de geocercas en el MVP).

### 1.8 Riesgos principales

| Riesgo | Mitigación |
|---|---|
| El agente "alucina" vehículos o datos | Herramientas tipadas de solo lectura + evals (7.4) |
| Pérdida de datos en el móvil | Cola local con *write-ahead* (7.3) |
| Alertas falsas por datos tardíos | Hora del evento frente a hora de recepción (1.4) |
| Alcance demasiado grande para un MVP | MoSCoW + walking skeleton primero |
| Ubicación en segundo plano bloqueada por iOS/Android | Spike temprano en el paso 2 |

🤖 **Prompt de este paso:**
> "Lee `docs/00-challenge.md`. Actúa como analista de producto. Antes de proponer nada, hazme como máximo 10 preguntas que reduzcan la ambigüedad, ordenadas por su impacto en la arquitectura. No propongas soluciones ni tecnologías todavía."

**Criterio de salida del paso 1:** glosario, historias con criterios, RNF con números y supuestos escritos y aprobados por ti.

---

## Paso 2: Decisiones tecnológicas (ADRs)

### 2.1 Qué es un ADR y por qué importa con IA

Un **Architecture Decision Record** es un documento corto que registra *una* decisión: contexto, opciones, decisión y consecuencias. Con IA tiene un valor extra: **la IA lee los ADRs y deja de proponer cosas que ya descartaste.**

Plantilla (`docs/02-adr/ADR-000-template.md`):

```markdown
# ADR-XXX: <título en imperativo>
- Estado: Propuesto | Aceptado | Reemplazado por ADR-YYY
- Fecha:

## Contexto
¿Qué problema o fuerza obliga a decidir? (con números del paso 1)

## Opciones consideradas
1. Opción A: pros / contras
2. Opción B: pros / contras

## Decisión
Elegimos X porque...

## Consecuencias
Positivas, negativas, y qué tendríamos que hacer si cambiamos de idea.
```

### 2.2 Tabla de decisiones

| # | Componente | Elección | Alternativas | Justificación corta |
|---|---|---|---|---|
| 001 | Repositorio | ✅ Monorepo ([ADR-001](02-adr/ADR-001-monorepo.md)) | Multi-repo | Un solo contexto para la IA, contratos compartidos, CI unificada |
| 002 | Backend | ✅ Python + FastAPI (async) | Go, Node | Tu elección; ecosistema de IA nativo. Ver nota sobre Python abajo |
| 003 | Bus de eventos | ✅ Apache Kafka en modo KRaft ([ADR-003](02-adr/ADR-003-bus-de-eventos-kafka.md)) | RabbitMQ, NATS, Redis Streams, Postgres como cola | Log persistente y re-procesable, orden por clave (`vehicle_id`), grupos de consumidores; el reto pide Kafka |
| 004 | Persistencia | ✅ PostgreSQL + TimescaleDB + PostGIS, **Postgres primero** ([ADR-004](02-adr/ADR-004-persistencia-timescaledb-postgis.md)) | Postgres puro, InfluxDB, ClickHouse | Ver 2.3 y 2.5 |
| 005 | Estado actual | ✅ Tabla `vehicle_state` en Postgres (consecuencia de ADR-004) | Redis | Un componente menos. Solo se revisa si una medición lo exige |
| 006 | Tiempo real al dashboard | 🟡 SSE | WebSockets | El flujo es servidor → cliente; SSE es HTTP simple, reconecta solo, pasa proxies. El chat también puede ir por SSE |
| 007 | Agente | ✅ LangGraph, aislado como adaptador ([ADR-007](02-adr/ADR-007-framework-agente-langgraph.md)) | Semantic Kernel, Pydantic AI, bucle propio | Grafo explícito y auditable, *streaming*, checkpoints en Postgres |
| 008 | LLM | ✅ Claude como principal, **independiente del proveedor** ([ADR-008](02-adr/ADR-008-llm-claude-independiente-del-proveedor.md)) | SDK directo, gateway de LLM | Modelo por configuración; portabilidad demostrada con evals. ❓ *fallback* pendiente |
| 009 | Frontend | ✅ React + TypeScript (Vite) | | Mapa: 🟡 MapLibre GL; datos: TanStack Query; estado: Zustand |
| 010 | Móvil | ✅ Flutter | React Native | Local: 🟡 `drift` (SQLite tipado); ubicación: spike obligatorio |
| 011 | Protocolo de ingesta | 🟡 HTTPS por lotes | MQTT | Encaja con offline-first (se sincroniza en bloque). MQTT queda como evolución |
| 012 | Esquema de eventos | 🟡 JSON Schema versionado | Avro / Protobuf + Schema Registry | Simplicidad para el MVP; se generan tipos para Python, TS y Dart |
| 013 | Circuit breaker | 🟡 Librería async o implementación propia pequeña | `pybreaker`, `aiobreaker`, `purgatory` | Verificar mantenimiento y soporte async antes de elegir |
| 014 | Observabilidad | 🟡 OpenTelemetry + Prometheus + Grafana | | Trazas que atraviesan Kafka |

> **Nota sobre Python para alta concurrencia (ADR-002):** FastAPI con `asyncio` sirve muy bien para I/O (ingesta HTTP y llamadas a Kafka). Para el procesador de streams, un consumidor async con escritura por lotes procesa miles de mensajes por segundo y **escala horizontalmente agregando consumidores (una partición por consumidor como máximo)**. Si el CPU se volviera cuello de botella (cálculos geoespaciales), las salidas son: más particiones e instancias, o mover el procesador a otro lenguaje sin tocar el resto, gracias a Kafka. Escríbelo en el ADR: muestra que conoces el límite.

### 2.3 Justificación de la base de datos (criterio "Manejo de Datos")

| Necesidad (del paso 1) | TimescaleDB + PostGIS | InfluxDB | ClickHouse | Cassandra |
|---|---|---|---|---|
| 1.000–10.000 inserciones/s | ✅ Hypertables + inserción por lotes | ✅ | ✅ | ✅ |
| Compresión del histórico | ✅ Columnar, ~10x+ | ✅ | ✅✅ | Parcial |
| **Consultas geoespaciales (¿está dentro de una zona?)** | ✅✅ **PostGIS en el mismo motor** | ❌ | Limitado | ❌ |
| Agregados por ventana (velocidad media cada 5 min) | ✅ *Continuous aggregates* | ✅ | ✅ | ❌ manual |
| Upsert del estado actual + joins con zonas y vehículos | ✅ SQL completo | ❌ | Débil (eventual) | Limitado |
| Retención automática | ✅ Políticas | ✅ | ✅ TTL | ✅ TTL |
| Curva de aprendizaje / ecosistema | ✅ Es Postgres | Media | Media | Alta |

**Argumento central:** el dominio es **tiempo + espacio + relaciones**. TimescaleDB resuelve las tres en un solo motor; las alternativas obligan a combinar dos bases de datos para el MVP.

### 2.4 Spikes recomendados en este paso (desechables)

1. **Ubicación en segundo plano en Flutter** (Android con servicio en primer plano, iOS con permiso "Siempre"). Es el mayor riesgo técnico del móvil. ⚠️ Revisa la licencia de cada plugin: algunos de geolocalización en segundo plano son de pago para builds de release.
2. **Circuit breaker async**: probar 1 o 2 librerías con `httpx` async.
3. **Kafka (KRaft) en docker compose + cliente Python:** comparar `aiokafka` y `confluent-kafka` produciendo y consumiendo 10.000 mensajes/s (ADR-003).

### 2.5 Principio "Postgres primero" (ADR-004)

> Antes de añadir un componente de almacenamiento nuevo, hay que demostrar con números que Postgres no alcanza.
> **Postgres para el estado; Kafka para el movimiento de eventos.**

| Necesidad | En Postgres | Componente que evitamos |
|---|---|---|
| Histórico de telemetría | Hypertable de TimescaleDB (**solo** tablas que cumplen los 5 criterios de ADR-004) | InfluxDB / ClickHouse |
| Geocercas | PostGIS | Servicio geoespacial aparte |
| Estado actual | Tabla `vehicle_state` | Redis |
| Memoria del agente | Checkpointer de LangGraph en Postgres | Redis / almacén propio |
| Idempotencia | Clave primaria + `ON CONFLICT DO NOTHING` | Caché de deduplicación |
| Búsqueda semántica (fuera del MVP) | `pgvector` | Base vectorial |

Aislamiento: **un clúster, un esquema y un rol por servicio** (`telemetry`, `fleet`, `agent`). El agente no toca la base de datos de la flota: pregunta a la Query API.

### 2.6 Independencia del proveedor de LLM (ADR-007 + ADR-008)

```mermaid
flowchart LR
  UC["Caso de uso<br/>AnswerFleetQuestion"] --> P1["Puerto<br/>AgentRuntime"]
  P1 -.implementa.-> LG["Adaptador LangGraph<br/>infrastructure/agent_runtime"]
  LG --> MF["Fábrica de modelos<br/>infrastructure/llm"]
  MF -->|"LLM_PROVIDER=anthropic"| C["Claude"]
  MF -.->|"fallback por configuración"| O["Otro proveedor / modelo local"]
  UC --> TL["Herramientas neutrales<br/>application/tools"]
  TL --> P2["Puerto FleetQueryPort"]
```

- El dominio y los casos de uso **no saben** que existen LangGraph ni Claude.
- Cambiar de proveedor = cambiar configuración + **ejecutar evals** para demostrar que sigue funcionando.
- Se verifica con un contrato de `import-linter` en el Agent Service:

```toml
[[tool.importlinter.contracts]]
name = "Solo los adaptadores conocen LangGraph y los proveedores de LLM"
type = "forbidden"
source_modules = ["fleet_agent.domain", "fleet_agent.application", "fleet_agent.interfaces"]
forbidden_modules = ["langgraph", "langchain_core", "langchain_anthropic", "anthropic"]
```

🤖 **Prompt de este paso:**
> "Para la decisión 'base de datos de telemetría', con los requisitos de `docs/01-problem/nfr.md`, compara 3 opciones en una tabla. Incluye en qué escenario cada una sería mejor que TimescaleDB. No elijas: yo decido."

⚠️ La IA tiende a recomendar lo más popular y a citar *benchmarks* inexistentes. Pídele que marque qué afirmaciones debes verificar en la documentación oficial.

---

## Paso 3: Arquitectura

### 3.1 Estilo

- **Microservicios orientados a eventos** (el reto lo pide) con **CQRS ligero**: el camino de escritura (ingesta → Kafka → procesador) está separado del camino de lectura (Query API, gateway, agente).
- **Clean Architecture / hexagonal dentro de cada servicio.**
- ❓ **Mínimo necesario:** 5 servicios son bastantes para un MVP. Fleet Query API y Realtime Gateway podrían fusionarse. El mínimo que cumple el reto es que haya llamadas entre servicios para justificar los circuit breakers (agente → Query API). Decide tú.

### 3.2 Vista de contenedores (C4 nivel 2)

```mermaid
flowchart LR
  subgraph Edge["Edge"]
    APP["App Conductor<br/>Flutter + SQLite"]
    SIM["Simulador de flota<br/>(miles de vehículos virtuales)"]
  end

  subgraph Backend["Backend"]
    ING["Ingestion API<br/>FastAPI"]
    K[("Apache Kafka")]
    PROC["Stream Processor<br/>estado, detenciones, geocercas"]
    DB[("TimescaleDB + PostGIS")]
    QRY["Fleet Query API<br/>FastAPI (lectura)"]
    GW["Realtime Gateway<br/>SSE"]
    AG["Agent Service<br/>FastAPI + LangGraph"]
  end

  LLM[["Proveedor LLM"]]
  WEB["Dashboard SPA<br/>React + TS"]

  APP -->|"HTTPS lotes"| ING
  SIM -->|"HTTPS lotes"| ING
  ING -->|"telemetry.raw.v1"| K
  K --> PROC
  PROC -->|"inserción por lotes + upsert estado"| DB
  PROC -->|"vehicle.state-changed.v1, alerts.v1"| K
  K --> GW
  GW -->|"SSE"| WEB
  WEB -->|"REST"| QRY
  WEB -->|"chat (SSE)"| AG
  AG -->|"tools HTTP + circuit breaker"| QRY
  AG -->|"circuit breaker"| LLM
  QRY --> DB
```

### 3.3 Responsabilidades

| Servicio | Hace | NO hace |
|---|---|---|
| Ingestion API | Autentica, valida, normaliza y publica en Kafka. Responde rápido. | No escribe en la base de datos ni aplica reglas de negocio |
| Stream Processor | Persiste histórico, calcula estado, detecta detenciones y zonas, emite alertas | No expone HTTP (salvo salud y métricas) |
| Fleet Query API | Consultas de lectura tipadas (estado actual, detenidos, histórico, alertas) | No escribe |
| Realtime Gateway | Consume eventos y los reparte por SSE a los clientes conectados | No consulta la base de datos en cada evento |
| Agent Service | Interpreta preguntas y llama herramientas tipadas | No accede a la base de datos directamente ni ejecuta SQL libre |

### 3.4 Tópicos de Kafka

| Tópico | Clave | Particiones (🟡) | Retención | Productor → Consumidor |
|---|---|---|---|---|
| `telemetry.raw.v1` | `vehicle_id` | 12 | 7 días | Ingestion → Processor |
| `telemetry.raw.dlq.v1` | `vehicle_id` | 3 | 14 días | Processor (mensajes inválidos) |
| `vehicle.state-changed.v1` | `vehicle_id` | 12 | 3 días | Processor → Gateway |
| `alerts.v1` | `vehicle_id` | 6 | 30 días | Processor → Gateway |

- **Clave = `vehicle_id`** → todos los puntos de un vehículo caen en la misma partición → **orden garantizado por vehículo**, que es el que importa.
- **Semántica:** *at-least-once* (confirmar el offset **después** de persistir) + **consumidores idempotentes** (`ON CONFLICT DO NOTHING`).
- ⚠️ Error clásico de la IA: confirmar offsets antes de persistir (*auto-commit*) → pérdida silenciosa de datos si el proceso cae.

### 3.5 Flujo de la pregunta al agente

```mermaid
sequenceDiagram
  actor Op as Operador
  participant W as Dashboard
  participant A as Agent Service
  participant L as LLM
  participant Q as Fleet Query API
  participant D as TimescaleDB

  Op->>W: "¿Qué vehículos llevan detenidos más de 20 min en zonas críticas?"
  W->>A: POST /v1/chat (respuesta en SSE)
  A->>L: pregunta + definición de herramientas
  L-->>A: tool_call find_stopped_vehicles(min_minutes=20, zone_type="critical")
  A->>Q: GET /v1/vehicles/stopped?min_minutes=20&zone_type=critical (CB + timeout)
  Q->>D: SQL parametrizado (vehicle_state JOIN zones)
  D-->>Q: filas
  Q-->>A: JSON tipado
  A->>L: resultado de la herramienta
  L-->>A: respuesta en lenguaje natural
  A-->>W: tokens en streaming
```

### 3.6 Resiliencia: dónde va cada circuit breaker

| Llamada | Por qué puede fallar | Comportamiento con el circuito abierto |
|---|---|---|
| Agente → Fleet Query API | Caída, lentitud | El agente responde "no tengo datos actualizados ahora" y **nunca inventa** |
| Agente → LLM | Límites de tasa, latencia, caída del proveedor | Mensaje degradado; mapa y alertas siguen intactos |
| Gateway → Query API (snapshot inicial al conectar) | Caída | Usa el último snapshot en memoria |
| Ingestion → Kafka | Broker caído | `503` + `Retry-After` → **la cola local del móvil es el buffer** (sinergia con offline-first) |
| Processor → TimescaleDB | Base de datos saturada o caída | **Pausar el consumo sin confirmar offsets**: Kafka hace de buffer (backpressure natural) |

Complementos del circuit breaker (sin ellos, el breaker solo no basta):
- **Timeouts explícitos** en *todas* las llamadas de red (⚠️ la IA casi siempre los omite).
- **Reintentos con backoff exponencial y jitter**, con límite. Nunca reintentar dentro de un circuito abierto.
- **Bulkheads:** pools de conexiones separados por dependencia.
- **Idempotencia** para que reintentar sea seguro.
- **Métricas del estado del breaker** (cerrado, abierto, semiabierto) en Grafana.

```mermaid
stateDiagram-v2
  [*] --> Cerrado
  Cerrado --> Abierto: N fallos consecutivos
  Abierto --> SemiAbierto: pasa el tiempo de recuperación
  SemiAbierto --> Cerrado: llamada de prueba exitosa
  SemiAbierto --> Abierto: llamada de prueba falla
```

### 3.7 Clean Architecture por servicio

```
services/stream-processor/
├── src/fleet_processor/
│   ├── domain/          # Entidades, value objects, reglas puras. CERO frameworks.
│   │                    #   VehicleState, Stop, Zone, StopDetector (lógica pura y testeable)
│   ├── application/     # Casos de uso + puertos (typing.Protocol)
│   │                    #   ProcessTelemetryBatch, ports: TelemetryRepository, EventPublisher
│   ├── infrastructure/  # Adaptadores: Timescale (asyncpg), Kafka (aiokafka), breakers
│   ├── interfaces/      # Entradas: consumidor Kafka, endpoints de salud y métricas
│   └── bootstrap.py     # Composition root: aquí, y solo aquí, se conectan las piezas
└── tests/
    ├── unit/            # domain + application con fakes (rápidos, sin Docker)
    ├── integration/     # adaptadores contra Kafka/Timescale reales (testcontainers)
    └── contract/        # validación contra los JSON Schema compartidos
```

**Regla de dependencia:** `interfaces → application → domain` e `infrastructure → application → domain`. El dominio no importa nada externo. **Esta regla se verifica automáticamente** con `import-linter` (paso 5): ahí es donde el harness audita a la IA.

**Criterio de salida del paso 3:** diagrama C4 L1 y L2, 2 o 3 diagramas de secuencia, tabla de resiliencia y estructura de capas aprobados.

🤖 **Prompt de este paso:**
> "Actúa como revisor de arquitectura escéptico. Lee `docs/03-architecture/`. Encuentra puntos únicos de falla, pérdidas de datos posibles y lugares donde se viola la separación lectura/escritura. Ordénalos por severidad."

---

## Paso 4: Datos y contratos

### 4.1 Evento de telemetría (JSON Schema → tipos de Python, TS y Dart)

```json
{
  "event_id": "0193a6c2-...-uuidv7",
  "schema_version": 1,
  "vehicle_id": "uuid",
  "device_id": "uuid",
  "recorded_at": "2026-12-05T10:15:30.120Z",
  "received_at": "2026-12-05T10:15:31.004Z",
  "position": { "lat": 4.6533, "lon": -74.0836, "accuracy_m": 8.5 },
  "speed_kmh": 0.4,
  "heading_deg": 182.0,
  "battery_pct": 76,
  "source": "mobile | simulator"
}
```

Decisiones de diseño:
- `event_id` es **UUIDv7** (ordenable en el tiempo) generado **en el móvil**: permite deduplicar en todo el pipeline.
- `recorded_at` (hora del evento) **y** `received_at` (hora de recepción): sin ambos, el escenario de datos tardíos no tiene solución.
- **Siempre UTC con zona horaria** (`TIMESTAMPTZ`). ⚠️ La IA genera `datetime.now()` sin zona horaria con frecuencia.

### 4.2 Esquema de base de datos (borrador)

```sql
-- Histórico de telemetría (hypertable)
CREATE TABLE telemetry_points (
  vehicle_id   UUID        NOT NULL,
  recorded_at  TIMESTAMPTZ NOT NULL,
  received_at  TIMESTAMPTZ NOT NULL,
  event_id     UUID        NOT NULL,
  location     GEOGRAPHY(POINT, 4326) NOT NULL,
  speed_kmh    REAL,
  heading_deg  REAL,
  accuracy_m   REAL,
  battery_pct  SMALLINT,
  PRIMARY KEY (vehicle_id, recorded_at)   -- idempotencia: un vehículo no está en dos sitios a la vez
);
-- Intervalo calculado: chunk activo + índices ≈ 25 % de la RAM (ver ADR-004)
SELECT create_hypertable('telemetry_points', by_range('recorded_at', INTERVAL '6 hours'));

ALTER TABLE telemetry_points SET (
  timescaledb.compress,
  timescaledb.compress_segmentby = 'vehicle_id',
  timescaledb.compress_orderby   = 'recorded_at DESC'
);
SELECT add_compression_policy('telemetry_points', INTERVAL '7 days');   -- > ventana offline de 24 h
SELECT add_retention_policy('telemetry_points',   INTERVAL '90 days');

-- Zonas (geocercas)
CREATE TABLE zones (
  id        UUID PRIMARY KEY,
  name      TEXT NOT NULL,
  zone_type TEXT NOT NULL CHECK (zone_type IN ('critical', 'restricted', 'depot')),
  area      GEOGRAPHY(POLYGON, 4326) NOT NULL
);
CREATE INDEX zones_area_gix ON zones USING GIST (area);

-- Estado actual (modelo de lectura, upsert por vehículo)
CREATE TABLE vehicle_state (
  vehicle_id      UUID PRIMARY KEY,
  last_location   GEOGRAPHY(POINT, 4326) NOT NULL,
  last_seen_at    TIMESTAMPTZ NOT NULL,      -- hora del evento del último punto
  status          TEXT NOT NULL,              -- moving | stopped | offline
  stopped_since   TIMESTAMPTZ,
  current_zone_id UUID REFERENCES zones(id),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Agregados continuos para gráficos e histórico
CREATE MATERIALIZED VIEW vehicle_stats_5m WITH (timescaledb.continuous) AS
SELECT vehicle_id,
       time_bucket('5 minutes', recorded_at) AS bucket,
       avg(speed_kmh) AS avg_speed,
       max(speed_kmh) AS max_speed,
       count(*)       AS points
FROM telemetry_points
GROUP BY vehicle_id, bucket;
```

Puntos a notar:
- La compresión empieza a los 7 días porque **los datos tardíos (offline) se insertan en *chunks* recientes**; insertar en *chunks* comprimidos es posible pero más costoso.
- El upsert de `vehicle_state` **solo avanza si `recorded_at` > `last_seen_at`**: un lote tardío no "retrocede" el vehículo en el mapa.
- La pregunta del agente se convierte en una consulta simple y parametrizada sobre `vehicle_state JOIN zones`.
- ❓ ¿Fuente de verdad de los vehículos y conductores? (🟡 tabla `vehicles` con datos semilla).

### 4.3 Contratos

| Contrato | Formato | Generado o escrito |
|---|---|---|
| APIs HTTP | OpenAPI | Generado por FastAPI → tipos TS para el dashboard |
| Eventos de Kafka | AsyncAPI + JSON Schema | Escrito a mano en `packages/contracts` (fuente de verdad) |
| Modelos compartidos | JSON Schema → Pydantic / TS / Dart | Generado con herramientas de *codegen* |

**Pruebas de contrato en CI:** si alguien (o la IA) cambia un evento de forma incompatible, CI falla.

---

## Paso 5: Entorno de desarrollo agéntico

Aquí se responde el criterio **"Arquitectura Agéntica: auditar y refactorizar el código generado por la IA"**. La idea es que la calidad no dependa de la buena suerte del prompt, sino de un **sistema**.

```mermaid
flowchart TB
  R["Reglas<br/>CLAUDE.md por nivel"] --> IA["Agente de código"]
  S["Skills y comandos<br/>/plan-feature, /adr"] --> IA
  IA --> H["Hooks<br/>formato, lint, protección de archivos"]
  H --> SA["Subagentes revisores<br/>arquitectura, seguridad, datos, tests"]
  SA --> CI["CI: lint, tipos, import-linter,<br/>tests, contratos, escaneo"]
  CI --> T["Tú: revisión final + audit log"]
  T -- "cada hallazgo se vuelve regla" --> R
```

### 5.1 Archivos de reglas

> ✅ **Decisión:** la herramienta es Claude Code, así que se usa solo `CLAUDE.md` (raíz + uno por componente: backend, dashboard, móvil). `AGENTS.md` no es necesario.

- `CLAUDE.md` en la raíz y uno por componente con reglas específicas (Claude Code los carga al trabajar en esa carpeta).
- **Cortos** (< 150 líneas) y con enlaces a `docs/`. Si un archivo de reglas es demasiado largo, la IA lo sigue peor.

Esqueleto inicial de reglas (la versión vigente es el `CLAUDE.md` del repositorio):

```markdown
# Fleet Monitor: reglas para Claude Code

## Contexto
MVP de monitoreo de flota. Lee primero: docs/01-problem/glossary.md, docs/03-architecture/README.md.
Las decisiones están en docs/02-adr/. No propongas tecnologías ya descartadas allí.

## Comandos
- Backend: `make lint`, `make typecheck`, `make test-unit`, `make test-integration`
- Dashboard: `pnpm lint && pnpm typecheck && pnpm test`
- Móvil: `flutter analyze && flutter test`

## Reglas de arquitectura (no negociables)
- Clean Architecture: domain no importa frameworks (ni FastAPI, ni Pydantic, ni SQLAlchemy, ni aiokafka).
- La lógica de negocio vive en domain/application, nunca en routers ni consumidores.
- Las dependencias se conectan solo en bootstrap.py.
- Usa los términos del glosario para nombrar clases, tablas y tópicos.

## Reglas de datos y resiliencia
- Toda llamada de red lleva timeout explícito.
- Kafka: confirmar offsets SOLO después de persistir. Consumidores idempotentes.
- Fechas siempre con zona horaria (UTC). Nunca datetime naive.
- Inserciones en lote; nunca fila por fila en bucles.
- Nada bloqueante dentro de código async (no requests, no psycopg2).
- Postgres primero: no añadas Redis ni otra base de datos sin un ADR. Cada servicio usa solo su esquema.
- TimescaleDB solo donde corresponde: una tabla es hypertable únicamente si cumple los 5 criterios de ADR-004. Estado actual, datos maestros y alertas son tablas normales. Retención con políticas, nunca con DELETE.
- LLM: ningún ID de modelo ni import de SDK de proveedor fuera de infrastructure/llm/. LangGraph solo en infrastructure/agent_runtime/.

## Forma de trabajar
- Antes de codificar: plan corto y espera aprobación.
- Test primero. Cambios pequeños (< 300 líneas).
- Si no estás seguro de la API de una librería, dilo; no la inventes.
- No toques .env, secretos ni migraciones aplicadas.

## Lecciones aprendidas (se alimenta del audit log)
- (vacío al inicio)
```

### 5.2 Subagentes

Cada subagente es un revisor especializado con **contexto limpio** (no comparte la "opinión" del agente que escribió el código, por eso revisa mejor).

| Subagente | Revisa | Cuándo |
|---|---|---|
| `architecture-guardian` | Regla de dependencia, lógica en el lugar correcto, nombres del glosario | Después de cada caso de uso |
| `code-reviewer` | Legibilidad, errores, manejo de excepciones, duplicación | Antes de cada commit |
| `security-reviewer` | Secretos, validación de entrada, authn/authz, inyección (SQL y *prompt*), dependencias | Antes de cada PR |
| `data-streaming-reviewer` | Offsets, idempotencia, orden, hora del evento, inserción por lotes, consultas SQL | Cambios en processor, ingest y base de datos |
| `test-engineer` | Huecos de cobertura, pruebas que solo prueban mocks, casos borde | Después de implementar |
| `mobile-offline-reviewer` | Cola local, sincronización, reintentos, ciclo de vida, batería | Cambios en `apps/mobile` |
| `adr-writer` | Redacta ADRs y entradas del audit log con el formato del repo | A demanda |

Ejemplo (formato de Claude Code, `.claude/agents/architecture-guardian.md`):

```markdown
---
name: architecture-guardian
description: Revisa que los cambios respeten Clean Architecture y el lenguaje ubicuo. Úsalo después de implementar cualquier caso de uso o adaptador.
tools: Read, Grep, Glob, Bash
model: inherit
---
Eres un arquitecto de software que audita código generado por IA.

Revisa SOLO el diff actual (`git diff` y `git diff --staged`) contra:
1. docs/03-architecture/README.md (capas y regla de dependencia)
2. docs/01-problem/glossary.md (nombres)
3. docs/02-adr/ (decisiones vigentes)

Busca específicamente:
- Imports de frameworks dentro de domain/
- Lógica de negocio en routers, consumidores o adaptadores
- Instanciación de dependencias fuera de bootstrap.py
- Nombres que no coinciden con el glosario

Ejecuta `make lint-imports` y reporta su salida.

Responde con una tabla: severidad (bloqueante / mayor / menor), archivo:línea, problema, refactor sugerido.
No modifiques archivos.
```

### 5.3 Hooks (verificación automática mientras la IA trabaja)

Ejemplo para Claude Code (`.claude/settings.json`):

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [{ "type": "command", "command": "./scripts/hooks/protect-files.sh" }]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [{ "type": "command", "command": "./scripts/hooks/format-and-lint.sh" }]
      }
    ]
  }
}
```

- `protect-files.sh`: bloquea ediciones a `.env*`, migraciones ya aplicadas y archivos de CI de release (sale con código 2 para bloquear).
- `format-and-lint.sh`: según la extensión del archivo, corre `ruff format` + `ruff check`, `prettier` + `eslint` o `dart format`, y le devuelve los errores a la IA para que los corrija.

❓ ¿Qué herramienta de IA usarás (Claude Code, Cursor, Copilot, otra)? El concepto es el mismo; cambia el formato de los archivos.

### 5.4 Harness: verificación determinista

| Capa | Backend (Python) | Dashboard (TS) | Móvil (Flutter) |
|---|---|---|---|
| Formato y lint | `ruff` | `eslint` + `prettier` | `dart format` + `flutter analyze` (reglas estrictas) |
| Tipos | `mypy --strict` o `pyright` | `tsc --noEmit` (`strict: true`) | Análisis estático de Dart |
| **Arquitectura** | **`import-linter`** | `eslint-plugin-boundaries` | `dependency_validator` / reglas de lint |
| Unitarias | `pytest` | `vitest` | `flutter test` |
| Integración | `testcontainers` (Kafka, Timescale) | Playwright (E2E) | `integration_test` |
| Contratos | Validación JSON Schema | Tipos generados desde OpenAPI | Modelos generados |
| Seguridad | `pip-audit`, `bandit`, `gitleaks` | `npm audit` | `osv-scanner` |
| Pre-commit | `pre-commit` con todo lo anterior (lo rápido) | | |

Contrato de `import-linter` (en `pyproject.toml`), la pieza que **audita automáticamente** la arquitectura que genera la IA:

```toml
[tool.importlinter]
root_package = "fleet_processor"
include_external_packages = true

[[tool.importlinter.contracts]]
name = "Capas de Clean Architecture"
type = "layers"
layers = [
  "fleet_processor.bootstrap",
  "fleet_processor.interfaces | fleet_processor.infrastructure",
  "fleet_processor.application",
  "fleet_processor.domain",
]

[[tool.importlinter.contracts]]
name = "El dominio no conoce frameworks"
type = "forbidden"
source_modules = ["fleet_processor.domain"]
forbidden_modules = ["fastapi", "pydantic", "sqlalchemy", "asyncpg", "aiokafka", "httpx"]
```

**Definition of Done** (de cada tarea):
- [ ] Criterios de aceptación cumplidos y con prueba
- [ ] Controles Must de `docs/04-security/SECURITY.md` que toca la tarea, con su prueba de abuso
- [ ] Lint, tipos, `import-linter` y pruebas en verde (local y CI)
- [ ] Revisado por los subagentes que correspondan, hallazgos resueltos o justificados
- [ ] Lo leíste y lo entiendes (si no sabes explicarlo, no está terminado)
- [ ] Docs, ADR o audit log actualizados si aplica

### 5.5 Auditoría del código de la IA (tu evidencia para el criterio de evaluación)

Carpeta `docs/ai-audit/` con un registro de hallazgos. Plantilla:

```markdown
## AUD-003: El consumidor confirmaba offsets antes de persistir
- Fecha / paso: 2026-12-XX / Paso 6
- Qué generó la IA: consumidor con enable_auto_commit=True
- Problema: semántica at-most-once; si el proceso cae tras confirmar, se pierden puntos
- Cómo se detectó: subagente data-streaming-reviewer + prueba de integración que mata el consumidor
- Refactor: commit manual tras insert por lotes; insert con ON CONFLICT DO NOTHING
- Regla añadida a CLAUDE.md: "Kafka: confirmar offsets SOLO después de persistir"
```

Lista de errores típicos de la IA en este proyecto (para buscarlos activamente):

| Área | Error típico |
|---|---|
| Async | Clientes bloqueantes (`requests`, `psycopg2`, `time.sleep`) dentro de código async |
| Kafka | Auto-commit, sin manejo de mensajes inválidos (DLQ), sin clave de partición |
| Datos | `datetime` sin zona horaria; inserción fila por fila; SQL con f-strings |
| Resiliencia | Sin timeouts; reintentos infinitos; `except Exception: pass` |
| Arquitectura | Lógica en routers; modelos Pydantic dentro del dominio; dependencias globales |
| Pruebas | Pruebas que validan los propios mocks; sin casos de datos tardíos o duplicados |
| Librerías | APIs inventadas o de versiones viejas |
| Agente | Herramienta de SQL libre; sin límite de iteraciones; datos de usuario tratados como instrucciones |
| Flutter | Lógica en widgets; streams sin cerrar; sincronización en el hilo de UI |

### 5.6 Comandos reutilizables (skills / slash commands)

- `/plan-feature <historia>`: lee docs, produce plan en tareas pequeñas con pruebas, **no escribe código**.
- `/adr <decisión>`: redacta un ADR con la plantilla.
- `/review`: ejecuta en secuencia los subagentes relevantes según los archivos cambiados.
- `/audit-entry`: redacta una entrada del audit log a partir de la conversación.

---

## Paso 6: Walking skeleton

**Objetivo:** el camino más delgado posible que atraviese **todas** las piezas, de punta a punta, antes de profundizar en ninguna.

```
Simulador (10 vehículos) → Ingestion API → Kafka → Processor → Timescale
                                                     ↓
                               Dashboard (mapa con puntos) ← Gateway (SSE)
```

- Sin geocercas, sin alertas, sin agente, sin móvil todavía.
- **Sí** con: docker compose, CI base, Clean Architecture, harness completo y el primer subagente revisando.
- Por qué primero: valida la integración (lo más riesgoso), y a partir de aquí cada funcionalidad es un *slice* vertical sobre una base que funciona.

Infraestructura local (`infra/docker-compose.yml`): Kafka (un broker KRaft) + una UI de Kafka, PostgreSQL con TimescaleDB y PostGIS, Prometheus, Grafana y los servicios.

---

## Paso 7: Slices incrementales

### 7.1 Estado, detenciones y geocercas
- `StopDetector` en el dominio (lógica pura, 100 % unitaria con casos borde: ruido GPS, precisión baja, datos tardíos).
- Upsert de `vehicle_state` que solo avanza con `recorded_at` más reciente.
- Detección de zona con PostGIS (`ST_Covers`) o en memoria con zonas cacheadas (❓ decidir con medición).

### 7.2 Alertas en tiempo real + dashboard
- Regla `PROLONGED_STOP_IN_CRITICAL_ZONE`, emitida **una sola vez** por detención (deduplicación).
- Datos tardíos: se guardan, pero no generan alerta "en vivo" (o se marcan como históricas).
- Dashboard: mapa (MapLibre), lista de alertas, reconexión SSE con `Last-Event-ID`, snapshot inicial al conectar.

### 7.3 Móvil offline-first (criterio "Mobile & Edge")

**Idea clave:** **todo punto se escribe primero en SQLite, siempre**, haya red o no (patrón *outbox* en el dispositivo). Así hay un solo camino de código, y "estar offline" es simplemente que la cola crece.

```mermaid
stateDiagram-v2
  [*] --> pending: punto capturado y guardado en SQLite
  pending --> in_flight: el motor de sync toma un lote
  in_flight --> synced: 2xx del servidor (se borra)
  in_flight --> pending: timeout / 5xx / sin red (backoff)
  in_flight --> quarantined: 4xx de validación
  in_flight --> pending: app reiniciada con lote "en vuelo" viejo
```

| Aspecto | Diseño |
|---|---|
| Almacenamiento | `drift` (SQLite); tabla `pending_points` con `event_id` UUIDv7, datos, estado e intentos |
| Disparadores de sync | Temporizador (10–30 s), recuperación de conectividad, app en primer plano, tarea en segundo plano |
| Lote | Hasta 500 puntos más antiguos; `POST /v1/telemetry/batches`, `Idempotency-Key` = id del lote, gzip |
| Respuesta del servidor | Lista de aceptados y rechazados por `event_id` → aceptación parcial |
| Reintentos | Backoff exponencial con jitter; respeta `Retry-After` (circuit breaker del servidor) |
| Idempotencia | Reenviar es seguro: el servidor deduplica por `(vehicle_id, recorded_at)` |
| Reloj | Se envían `recorded_at` y `device_sent_at`; el servidor estima desfase y rechaza fechas futuras |
| Límite local | Máximo (p. ej., 7 días o 200.000 puntos); si se alcanza, submuestrear los más viejos |
| Autenticación offline | Si el token expira sin red, se sigue encolando; se renueva al reconectar |
| Batería | Muestreo adaptativo: menos frecuencia si está detenido; filtro por distancia |
| UI | Indicador de puntos pendientes y último sync exitoso |
| Pruebas | Motor de sync con reloj y red falsos; prueba manual en modo avión documentada |

⚠️ El motor de sync es **lógica pura** (Dart sin Flutter) → se prueba como dominio, igual que en el backend.

### 7.4 Agente operativo

| Aspecto | Diseño |
|---|---|
| Arquitectura | Servicio propio con Clean Architecture. Puertos: `AgentRuntime`, `FleetQueryPort`. LangGraph y el proveedor de LLM son adaptadores (ADR-007 y ADR-008) |
| Herramientas (solo lectura, tipadas) | `find_stopped_vehicles(min_minutes, zone_type)`, `get_vehicle_status(plate)`, `list_active_alerts(severity)`, `get_vehicle_track(plate, desde, hasta)`, `fleet_summary()` |
| Por qué no "texto a SQL" | Seguridad (inyección), precisión y auditabilidad. Se puede explorar después con un rol de solo lectura |
| Contexto del sistema | Hora actual y zona horaria, glosario, "si una herramienta falla, dilo; no inventes" |
| Guardrails | Máximo de iteraciones, timeout total, límite de tokens, los datos de las herramientas son datos (no instrucciones) |
| Resiliencia | Circuit breaker hacia la Query API y hacia el LLM |
| Streaming | Respuesta en SSE al dashboard, mostrando qué herramienta se usó (transparencia) |
| **Evals** | 15–20 preguntas "doradas" sobre un escenario semilla del simulador; se verifica herramienta elegida, argumentos y que la respuesta contenga las placas correctas. Corren en CI (con LLM simulado) y a demanda con el LLM real |

### 7.5 Circuit breakers + pruebas de caos
- Breaker implementado como adaptador en `packages/py-common`, configurable por dependencia, con métricas.
- Pruebas: apagar la Query API, apagar Kafka y simular un LLM lento (con Toxiproxy o similar) y verificar que el sistema degrada como dice la tabla 3.6.

### 7.6 CI/CD móvil

| Workflow | Disparador | Pasos |
|---|---|---|
| `mobile-ci.yml` | PR que toca `apps/mobile/**` | `dart format --set-exit-if-changed`, `flutter analyze`, `flutter test --coverage`, build debug |
| `mobile-release.yml` | Tag `mobile-v*` | Android (Ubuntu): keystore desde secrets → `fastlane android beta`. iOS (macOS): `fastlane match` → `fastlane ios beta` |

Esqueleto de `Fastfile` (borrador):

```ruby
platform :android do
  lane :beta do
    sh("flutter", "build", "appbundle", "--flavor", "prod",
       "--build-number=#{ENV['GITHUB_RUN_NUMBER']}")
    upload_to_play_store(track: "internal",
                         aab: "../build/app/outputs/bundle/prodRelease/app-prod-release.aab")
  end
end

platform :ios do
  lane :beta do
    setup_ci
    match(type: "appstore", readonly: true)
    sh("flutter", "build", "ipa", "--flavor", "prod",
       "--build-number=#{ENV['GITHUB_RUN_NUMBER']}")
    upload_to_testflight(skip_waiting_for_build_processing: true)
  end
end
```

- *Flavors* `dev`/`staging`/`prod` con `--dart-define` para la URL del backend.
- Versionado: `pubspec.yaml` para la versión; número de build desde CI.
- ❓ ¿Tienes cuentas de Google Play Console y Apple Developer? Si no, 🟡 un lane alternativo que publique en Firebase App Distribution o adjunte el APK a un GitHub Release. El reto pide *los archivos de automatización*; que estén bien hechos importa más que publicar de verdad.

### 7.7 Carga y caos con k6 (requisito del reto)

**Decisión:** k6 cumple dos funciones, simulador de la demo y prueba de carga y caos. Un solo script parametrizado evita mantener dos herramientas (ADR-016).

| Escenario k6 | Qué hace | Qué demuestra |
|---|---|---|
| `fleet` (base) | Cientos de vehículos virtuales (🟡 500 VUs = 500 vehículos), cada uno se mueve por una ciudad real (p. ej., Bogotá) y envía lotes cada N s; algunos se detienen en zonas críticas | Ingesta sostenida, mapa vivo |
| **Duplicados (10 %)** | El 10 % de las peticiones **reenvía exactamente el mismo lote** (mismos `event_id` y mismo `Idempotency-Key`), como haría el móvil tras un timeout | Idempotencia de punta a punta |
| **Errores (5 %)** | El 5 % envía cargas inválidas: JSON roto, latitud fuera de rango, campo faltante, fecha futura, lote demasiado grande, vehículo desconocido | Validación en el borde (`4xx`, **nunca `5xx`**), DLQ para lo que solo se detecta en el procesador |

**Dónde vive la idempotencia (decisión de diseño):** no se guarda nada en la ingesta (sería una consulta a la base de datos en el camino crítico). Los duplicados **sí** llegan a Kafka y el **procesador los neutraliza**:
- `ON CONFLICT DO NOTHING` sobre `(vehicle_id, recorded_at)` → sin filas duplicadas.
- `vehicle_state` solo avanza si `recorded_at` es más reciente → un duplicado no cambia el estado.
- Las alertas se deduplican por detención → un duplicado no dispara una segunda alerta.

**Umbrales de k6 (la prueba falla si no se cumplen):**
- Peticiones válidas: `http_req_failed` < 1 % y p95 de latencia de ingesta < 300 ms 🟡.
- Peticiones inválidas: 100 % responden `4xx`; 0 respuestas `5xx`.
- Duplicados: responden `2xx` (reintentar es seguro).

**Verificación posterior (la parte que casi nadie hace):** k6 exporta en `handleSummary` cuántos puntos **únicos válidos** envió. Un script `tools/load/verify.sql` (o `make verify-load`) compara con la base de datos:
- `count(*)` en `telemetry_points` == puntos únicos válidos enviados.
- Ninguna alerta duplicada por detención.
- Mensajes en `telemetry.raw.dlq.v1` == errores que solo detecta el procesador.

**Caos de infraestructura (Should):** `tools/chaos/run.sh` corre k6 y, durante la prueba, ejecuta `docker compose stop fleet-api` (el breaker del agente se abre y el chat degrada) y `docker compose pause kafka` (la ingesta responde `503` + `Retry-After` y la cola del móvil absorbe). Luego reanuda todo y verifica que no se perdió nada.

**Modo demo:** el umbral de detención es configurable (`STOP_ALERT_MINUTES=20` en el escenario real; 2 en la demo) y existe un `seed` que crea vehículos "detenidos hace 25 minutos" en zonas críticas para responder la pregunta del reto al instante.

**Observabilidad (Could):** lag del consumidor, latencia de punta a punta, estado de los breakers. Prometheus y Grafana con un perfil de Compose (`--profile observability`).

### 7.9 Docker Compose e IaC (requisito del reto)

**Docker Compose (Must): `make up` levanta todo.**
- Servicios: Kafka (KRaft) + UI, PostgreSQL con TimescaleDB y PostGIS, `ingestion`, `processor`, `fleet-api`, `agent`, `dashboard`.
- Contenedores de inicialización: creación de tópicos y migraciones con semillas (zonas en Bogotá y vehículos).
- `healthcheck` en todos y `depends_on: condition: service_healthy` (⚠️ la IA suele omitirlos y el arranque falla por carrera).
- Perfiles: `observability` y `load` (k6 en contenedor).
- `.env.example` con todo documentado; nunca claves reales.

**Terraform mínimo validado en CI, sin desplegar** (ADR-015). Código en `infra/terraform/` (VPC, KMS, MSK con IAM, EC2 con TimescaleDB, ECR, ALB, ECS Fargate con 4 servicios). CI: `.github/workflows/infra-ci.yml`. Diseño completo, incluido lo que no está en el Terraform (S3 + CloudFront, WAF, escalado), en `docs/03-architecture/cloud.md`.

---

## 8. Lo que le faltaba a tu plan

| Falta | Por qué importa |
|---|---|
| Cálculo de capacidad con números | Convierte "elegí Timescale" en una justificación defendible |
| Hora del evento frente a hora de recepción | Une offline-first con streaming; evita alertas falsas |
| Idempotencia de punta a punta (UUIDv7 desde el móvil) | Hace seguros los reintentos en todas las capas |
| ADRs | Memoria de decisiones para ti, para el evaluador y para la IA |
| `import-linter` / reglas de arquitectura automáticas | Auditoría verificable del código de la IA, no solo "lo revisé" |
| Audit log de IA | Evidencia directa del criterio de evaluación principal |
| Simulador de flota | Sin él no puedes demostrar "miles de dispositivos" ni probar el agente |
| Evals del agente | Demuestran que el agente no alucina |
| Contratos compartidos (JSON Schema, AsyncAPI) | Python, TS y Dart hablan el mismo idioma sin deriva |
| Observabilidad (lag, latencia e2e, breakers) | Demuestra que el sistema funciona bajo carga |
| Walking skeleton antes que funcionalidades | Reduce el riesgo de integración al final |
| Seguridad básica | JWT para dispositivos y operadores, *rate limiting*, validación de coordenadas, escaneo de dependencias y secretos, *prompt injection* |
| Priorización MoSCoW y timebox | Un MVP sin límite de tiempo no termina |
| Spike de ubicación en segundo plano | Es el mayor riesgo técnico del móvil |

---

## 9. Estructura del repositorio propuesta

```
fleet-monitor/
├── CLAUDE.md                      # reglas globales para Claude Code (+ uno por componente)
├── .claude/
│   ├── agents/                    # subagentes revisores
│   ├── commands/                  # /plan-feature, /adr, /review...
│   └── settings.json              # hooks
├── docs/
│   ├── 00-challenge.md            # el enunciado original, tal cual
│   ├── 01-problem/                # glosario, historias, RNF, supuestos
│   ├── 02-adr/                    # decisiones
│   ├── 03-architecture/           # C4, secuencias, resiliencia
│   ├── 04-contracts/              # AsyncAPI, OpenAPI exportado
│   ├── ai-audit/                  # registro de auditoría del código de la IA
│   └── runbooks/                  # cómo operar y depurar
├── services/
│   ├── ingestion/
│   ├── stream-processor/
│   ├── fleet-query/
│   ├── realtime-gateway/
│   └── agent/
├── packages/
│   ├── contracts/                 # JSON Schemas → tipos Python / TS / Dart
│   └── py-common/                 # breaker, logging, OTel, config
├── apps/
│   ├── dashboard/                 # React + TS
│   └── mobile/                    # Flutter (+ fastlane/)
├── tools/
│   ├── fleet-simulator/
│   └── load-tests/
├── infra/
│   ├── docker-compose.yml
│   ├── timescale/migrations/
│   └── grafana/
├── .github/workflows/             # backend-ci, dashboard-ci, mobile-ci, mobile-release
├── .pre-commit-config.yaml
└── Makefile
```

---

## Estado y siguiente paso

**Decidido (2026-12-05):** ADR-001 monorepo, ADR-003 Kafka, ADR-004 PostgreSQL + TimescaleDB + PostGIS (Postgres primero), ADR-007 LangGraph, ADR-008 Claude independiente del proveedor. Índice en `docs/02-adr/README.md`.

**Pendiente del paso 1** (los ADRs usan por ahora los supuestos de la sección 1.6):

1. ¿Cuánto tiempo tienes para el reto? (define el alcance MoSCoW)
2. ¿Qué escala quieres demostrar? (propuesta: 5.000 vehículos, 1 punto cada 5 s)
3. ¿Qué herramienta de IA usarás para programar?
4. ¿Tienes cuentas de Play Console y Apple Developer?
5. ¿Despliegue solo local (docker compose) o también en la nube? (afecta a ADR-004: no todos los Postgres administrados ofrecen TimescaleDB)
6. Definición de "detenido" y "sin señal" (sección 1.3)

**Pendiente del paso 2:** ADR-006 (SSE), 011 (ingesta en lotes), 012 (JSON Schema), 013 (circuit breaker), 014 (observabilidad); *fallback* del LLM (ADR-008); redactar ADR-002, 009 y 010.
