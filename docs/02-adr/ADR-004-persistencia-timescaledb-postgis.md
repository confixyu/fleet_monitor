# ADR-004: Persistencia en PostgreSQL con TimescaleDB y PostGIS (principio "Postgres primero")

- **Estado:** Aceptado
- **Fecha:** 2026-12-05
- **Relacionado con:** ADR-003 (Kafka), ADR-007 (LangGraph), ADR-008 (LLM)

## Contexto

Supuestos de capacidad ([requirements.md §4](../01-problem/requirements.md#4-capacidad-cálculo-de-referencia)):

- **86,4 millones de filas/día** (1.000 puntos/s), unos 10 GB/día sin comprimir.
- Consultas mezclan **tiempo** (últimos N minutos, agregados por ventana), **espacio** (¿está dentro de una zona crítica?) y **relaciones** (vehículo, conductor, zona).
- El estado actual de cada vehículo se actualiza continuamente y lo leen el dashboard y el agente.
- Retención de 90 días para datos crudos y 1 año para agregados.

Además, el equipo prioriza **PostgreSQL tanto como sea posible**: menos componentes, una sola tecnología que dominar, SQL estándar y portabilidad.

## Principio "Postgres primero"

> Antes de añadir un componente de almacenamiento nuevo, hay que demostrar (con números) que Postgres no alcanza.

| Necesidad | Solución en Postgres | Componente que evitamos |
|---|---|---|
| Histórico de telemetría | Hypertable de TimescaleDB | InfluxDB / ClickHouse |
| Geocercas y "¿dentro de qué zona?" | PostGIS (`GEOGRAPHY`, índice GiST, `ST_Covers`) | Servicio geoespacial aparte |
| Estado actual por vehículo | Tabla `vehicle_state` con upsert | Redis |
| Agregados para gráficos | *Continuous aggregates* | Jobs de agregación propios |
| Retención | Políticas de retención | Scripts de limpieza |
| Memoria y checkpoints del agente | Checkpointer de LangGraph sobre Postgres | Redis / almacén propio |
| Idempotencia de lotes | Clave primaria + `ON CONFLICT DO NOTHING` | Caché de deduplicación |
| Búsqueda semántica (si llegara a hacer falta) | `pgvector` (fuera del MVP) | Base vectorial aparte |

**Dónde NO usamos Postgres:** como bus de eventos. El movimiento de eventos va por Kafka (ADR-003).

## Cuándo una tabla debe ser hypertable (y cuándo no)

TimescaleDB es una **extensión** de Postgres: conviven tablas normales e hypertables en la misma base. **No todo lo que tiene una fecha es una serie de tiempo.** Una tabla es hypertable solo si cumple **los 5 criterios**:

| # | Criterio | Pregunta |
|---|---|---|
| 1 | Eje temporal natural | ¿Cada fila es una medición o un evento ocurrido en un instante (hora del evento)? |
| 2 | Solo agregar | ¿Casi solo se insertan filas y casi nunca se actualizan o borran una a una? |
| 3 | Volumen alto y creciente | ¿Crece sin límite (millones de filas por día)? |
| 4 | Consultas por rango de tiempo | ¿Casi todas las consultas filtran por "últimos N minutos/horas/días"? |
| 5 | Ciclo de vida por antigüedad | ¿Lo viejo se puede comprimir, agregar o borrar por edad? |

| Tabla | 1 | 2 | 3 | 4 | 5 | Resultado |
|---|---|---|---|---|---|---|
| `telemetry.telemetry_points` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ **Hypertable** con compresión y retención |
| `telemetry.vehicle_stats_5m` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ **Agregado continuo** sobre la hypertable |
| `fleet.vehicle_state` | ❌ | ❌ upsert constante | ❌ 1 fila por vehículo | ❌ | ❌ | ❌ Tabla normal (modelo de lectura) |
| `fleet.vehicles`, `fleet.zones` | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ Tablas normales (datos maestros) |
| `fleet.alerts` | ✅ | ❌ cambia de estado (abierta → atendida) | ❌ cientos por día | Parcial | Parcial | ❌ Tabla normal |
| `fleet.stops` (detenciones históricas) | ✅ | Parcial (se abre y luego se cierra) | Medio (~150.000/día) | ✅ | ✅ | ❌ Tabla normal en el MVP; **candidata** a hypertable si una medición lo justifica |
| `agent.*` (checkpoints de LangGraph) | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ Las gestiona LangGraph |

**Antipatrones (errores típicos de la IA):**

- Convertir todas las tablas con fecha en hypertables.
- Calcular la "última posición" con `DISTINCT ON` sobre la hypertable de miles de millones de filas, en vez de leer `vehicle_state`.
- Usar `DELETE ... WHERE recorded_at < ...` para la retención, en vez de la política de retención (que borra *chunks* enteros, sin fragmentación ni vacuum pesado).
- Comprimir demasiado pronto: los datos tardíos de los móviles caerían en *chunks* comprimidos.
- Elegir el intervalo de *chunk* "a ojo" (ver abajo).

**Cuándo TimescaleDB no haría falta ni para la telemetría:** con una flota pequeña (por ejemplo, 100 vehículos, unos 1,7 millones de filas por día), Postgres puro con particionado nativo e índice BRIN bastaría. La decisión depende de la escala de diseño ([requirements.md §4](../01-problem/requirements.md#4-capacidad-cálculo-de-referencia)).

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| **PostgreSQL + TimescaleDB + PostGIS** | Sigue siendo Postgres (mismos drivers, SQL y herramientas). Particionado automático por tiempo, compresión columnar, agregados continuos, retención. Tiempo + espacio + relaciones en un solo motor | Algunas funciones (compresión, agregados continuos) tienen licencia propia de Timescale; no todos los Postgres administrados ofrecen la extensión |
| PostgreSQL puro con particionado nativo (+ `pg_partman`, `pg_cron`) | Máxima portabilidad; disponible en cualquier Postgres administrado | Compresión, agregados incrementales y retención habría que construirlos a mano |
| InfluxDB | Especializado en series de tiempo | Sin PostGIS ni joins relacionales: obliga a una segunda base de datos |
| ClickHouse | Excelente para analítica masiva | Débil para upserts del estado actual. Otra tecnología más. Geoespacial limitado |

## Decisión

**PostgreSQL con las extensiones TimescaleDB y PostGIS**, como única base de datos del sistema.

### Aislamiento entre servicios (un clúster, fronteras claras)

Un microservicio no debería leer las tablas de otro. Para el MVP usamos **un clúster, con esquemas y roles separados**:

| Esquema | Contiene | Escribe | Lee |
|---|---|---|---|
| `telemetry` | `telemetry_points`, agregados continuos | `processor_rw` | `query_ro` |
| `fleet` | `vehicles`, `zones`, `vehicle_state`, `alerts` | `processor_rw` | `query_ro` |
| `agent` | Checkpoints y conversaciones de LangGraph | `agent_rw` | `agent_rw` |

- El **agente no tiene acceso a `telemetry` ni a `fleet`**: consulta solo a través de la Fleet Query API (con circuit breaker). Esto también protege contra el uso indebido de herramientas por parte del LLM.
- El **Realtime Gateway no accede a la base de datos**: consume eventos de Kafka y pide el snapshot inicial a la Query API.

### Detalles técnicos

- Imagen: `timescale/timescaledb-ha` (PostgreSQL 17 con TimescaleDB y PostGIS), con versión fijada en `docker-compose.yml` y en Terraform.
- Driver: `asyncpg` (async nativo; inserción por lotes con `COPY`).
- Migraciones: **Alembic con SQL explícito** (`op.execute`), sin autogeneración desde modelos ORM, en `infra/db/migrations/`. El SQL de Timescale queda explícito y revisable. Alembic (y SQLAlchemy, que lo requiere) se usa solo para migrar, nunca dentro de los servicios; su versión se fija y aprueba al incorporarlo.
- Escritura: siempre **por lotes** (`COPY` o inserción múltiple), nunca fila por fila.
- **Intervalo de *chunk* calculado, no supuesto:** el *chunk* activo (datos + índices) debería caber en aproximadamente el 25 % de la RAM de la base de datos (pauta de la documentación de TimescaleDB). Con unos 10 GB/día sin comprimir y 16 GB de RAM (4 GB de presupuesto), un *chunk* de 1 día no cabe → **6 horas** (unos 2,5 GB más índices). Se recalcula si cambia la escala de diseño.
- Compresión a partir de 7 días: mayor que la ventana offline de 24 h, para que los datos tardíos caigan en *chunks* sin comprimir.

## Consecuencias

- ✅ Un solo motor para dominar, respaldar, monitorear y explicar.
- ✅ La pregunta estrella del agente es un `JOIN` parametrizado entre `vehicle_state` y `zones`.
- ✅ El histórico comprimido cabe en unos 90 GB para 90 días (según los supuestos).
- ⚠️ **Licencias y portabilidad:** la compresión y los agregados continuos requieren TimescaleDB autoadministrado o un servicio que la ofrezca. Algunos Postgres administrados no incluyen la extensión. En AWS (ADR-015): EC2 con TimescaleDB autoadministrada o Timescale Cloud; RDS no sirve para este diseño.
- ⚠️ Una base de datos compartida es un punto único de falla para el MVP: lo mitigan los breakers, Kafka como buffer y la degradación controlada ([resilience.md](../03-architecture/resilience.md)).
- ↩️ **Plan de salida:** el SQL específico de Timescale vive solo en las migraciones y en los adaptadores de repositorio (`infrastructure/persistence/`). Si hubiera que salir de Timescale, se reemplaza por particionado nativo + `pg_partman` + vistas materializadas con `pg_cron`, **sin tocar el dominio ni los casos de uso**.
- 📝 **Reglas para la IA:** "Inserciones siempre por lotes. SQL siempre parametrizado. Ningún servicio accede a esquemas que no le pertenecen. `TIMESTAMPTZ` siempre."
