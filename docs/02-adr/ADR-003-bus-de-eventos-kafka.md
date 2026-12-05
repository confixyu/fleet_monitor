# ADR-003: Usar Apache Kafka como bus de eventos

- **Estado:** Aceptado
- **Fecha:** 2026-12-05
- **Relacionado con:** ADR-004 (persistencia), ADR-012 (esquemas de eventos)

## Contexto

Supuestos de capacidad ([requirements.md §4](../01-problem/requirements.md#4-capacidad-cálculo-de-referencia)):

- 5.000 vehículos × 1 punto cada 5 s = **1.000 puntos/s sostenidos**.
- **Picos de unas 10x** cuando muchos móviles reconectan a la vez y sincronizan su cola offline.
- Varios consumidores independientes del mismo flujo: persistencia, cálculo de estado, alertas y tiempo real.
- Hay que **re-procesar** el histórico si cambia una regla (por ejemplo, el umbral de "detenido").
- El orden importa **por vehículo**, no globalmente.

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| **Apache Kafka** | Log persistente y re-procesable. Orden por clave de partición. Grupos de consumidores independientes. Absorbe picos. Estándar de facto; es un requisito | Operación más compleja. Semántica de entrega que hay que entender bien |
| RabbitMQ | Simple, enrutamiento flexible | Los mensajes se borran al consumirse: no hay re-procesamiento. Orden por clave más difícil de garantizar |
| NATS JetStream | Ligero, rápido | Ecosistema más pequeño; el requisito es Kafka |
| Redis Streams | Simple si ya hay Redis | Retención limitada por memoria. No tenemos Redis (ver ADR-004, Postgres primero) |
| Postgres como cola (`SKIP LOCKED`, pgmq) | Coherente con "Postgres primero". Un componente menos | Los picos de reconexión cargarían la misma base de datos que sirve consultas. Re-procesamiento y fan-out a varios consumidores más pobres |

> **Por qué no Postgres aquí, si priorizamos Postgres:** el principio es *Postgres para el estado, Kafka para el movimiento de eventos*. Usar la base de datos como cola acopla el pico de ingesta con la latencia de las consultas del dashboard y del agente, justo lo que queremos desacoplar.

## Decisión

**Apache Kafka en modo KRaft (sin ZooKeeper).**

| Aspecto | Decisión |
|---|---|
| Local | Un broker KRaft en `docker compose` con la imagen oficial `apache/kafka`, más una UI web para inspeccionar tópicos |
| Producción | Kafka administrado de cualquier proveedor compatible con el protocolo, **sin lock-in**: el protocolo Kafka es el contrato |
| Clave de partición | `vehicle_id` → orden garantizado por vehículo |
| Tópicos | `telemetry.raw.v1`, `telemetry.raw.dlq.v1`, `vehicle.state-changed.v1`, `alerts.v1` (detalle en [`contracts/asyncapi.yaml`](../../contracts/asyncapi.yaml)) |
| Versionado | Sufijo `.vN` en el nombre del tópico ante cambios incompatibles |
| Productor | `acks=all`, idempotencia del productor activada, compresión configurable (`zstd` o `lz4`), *batching* con `linger` corto |
| Consumidor | `enable.auto.commit=false`; **confirmar offset solo después de persistir**; consumidores idempotentes |
| Mensajes inválidos | A la DLQ con el error en los headers; nunca bloquean la partición |
| Trazas | Propagar `traceparent` (OpenTelemetry) en los headers |

### Cliente de Python: `aiokafka`

| Cliente | A favor | En contra |
|---|---|---|
| **`aiokafka`** | Async nativo con `asyncio`, igual que el resto del backend | Menor rendimiento por proceso que librdkafka |
| `confluent-kafka` | Basado en librdkafka: más rendimiento, mantenido por Confluent | Soporte async menos directo; extensión nativa |

**Decisión:** `aiokafka`. El cliente queda aislado en `infrastructure/messaging/`: si la prueba de carga muestra que es el cuello de botella, se reemplaza por `confluent-kafka` sin tocar el dominio ni los casos de uso.

## Consecuencias

- ✅ La ingesta responde rápido aunque la base de datos esté lenta: Kafka amortigua.
- ✅ Re-procesamiento: un nuevo consumidor puede leer desde el principio de la retención.
- ✅ Escalado horizontal del procesador: hasta un consumidor por partición (12 particiones = 12 instancias).
- ⚠️ *At-least-once* obliga a que **todo consumidor sea idempotente** (regla en `AGENTS.md`).
- ⚠️ Un componente más que operar y monitorear (lag del consumidor en Grafana).
- 📝 **Regla para la IA:** "Kafka: nunca auto-commit. Confirmar offsets solo después de persistir. Todo productor usa `vehicle_id` como clave."
