# Procesamiento de streams (`processor`)

> Diseño del servicio que convierte puntos crudos en histórico, estado, detenciones y alertas. Flujos en [flows.md](../03-architecture/flows.md) (F2, F3).

## 1. Garantías

| Garantía | Cómo se logra |
|---|---|
| **Sin pérdidas** | Commit de offsets solo después de persistir y publicar; ante errores, no se confirma y Kafka reentrega |
| **Sin duplicados** | `ON CONFLICT DO NOTHING` en el histórico; alertas únicas por detención (`UNIQUE (alert_type, stop_id)`) |
| **Estado monótono** | `vehicle_state` solo avanza si `recorded_at > last_seen_at` |
| **Orden por vehículo** | Clave de partición `vehicle_id`; dentro de un lote se ordena por `recorded_at` |
| **Sin alertas falsas por datos tardíos** | Las alertas en vivo solo se generan a partir de puntos "en vivo" (sección 5) |

Resultado: semántica *at-least-once* en la entrega con **efecto *exactly-once*** en los datos.

## 2. Bucle de consumo

```
loop:
  mensajes = consumer.getmany(max_records=500, timeout_ms=200)
  válidos, inválidos = deserializar_y_validar(mensajes)       # contra telemetry-point.v1
  publicar inválidos en telemetry.raw.dlq.v1 (headers: error.stage, error.reason, offset original)
  INSERT ... ON CONFLICT DO NOTHING de válidos (un solo INSERT por lote)
  zonas = consulta PostGIS por lote (sección 4)
  por vehículo, en orden de recorded_at: aplicar reglas (secciones 3–5)
  en una transacción: UPSERT vehicle_state, INSERT/UPDATE stops, INSERT alerts ON CONFLICT DO NOTHING
  publicar vehicle.state-changed.v1 y alerts.v1
  commit de offsets
on error de base de datos: no confirmar, pausar el consumo, reintentar con backoff
on SIGTERM: terminar el lote en curso, confirmar y cerrar
```

## 3. Detección de detenciones (`StopDetectionRules` dentro del agregado `VehicleTracking`)

| Parámetro | Valor | Variable |
|---|---|---|
| Velocidad de detención | < 3 km/h | `STOP_SPEED_KMH` |
| Radio de detención | < 30 m del punto ancla | `STOP_RADIUS_M` |
| Tiempo mínimo | > 60 s | `STOP_MIN_SECONDS` |
| Histéresis de salida | ≥ 5 km/h **o** > 50 m del ancla | `STOP_EXIT_SPEED_KMH`, `STOP_EXIT_RADIUS_M` |

```mermaid
stateDiagram-v2
  [*] --> moving
  moving --> candidate: velocidad < 3 km/h (se fija el ancla)
  candidate --> moving: se aleja > 30 m o acelera
  candidate --> stopped: > 60 s dentro del radio (stopped_since = inicio del candidato)
  stopped --> moving: ≥ 5 km/h o > 50 m del ancla (se cierra la detención)
  moving --> offline: sweeper, sin puntos > 5 min
  stopped --> offline: sweeper, sin puntos > 5 min
  offline --> moving: llega un punto nuevo
```

- La **histéresis** evita que el ruido del GPS haga oscilar el estado entre `stopped` y `moving`.
- Los puntos con precisión mala (`accuracy_m > 100`) no mueven el ancla.
- Al pasar a `stopped` se abre una fila en `fleet.stops`; al salir, se cierra (`ended_at`).
- `stopped_since` usa **hora del evento**, nunca la hora de procesamiento.

## 4. Detección de zonas

Una sola consulta por lote de Kafka, aprovechando el índice GiST (Postgres primero, sin dependencias geométricas extra):

```sql
SELECT p.idx, z.id, z.zone_type
FROM unnest($1::float8[], $2::float8[]) WITH ORDINALITY AS p(lon, lat, idx)
JOIN fleet.zones z ON ST_Covers(z.area, ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326)::geography);
```

Si un punto cae en varias zonas, prevalece la de mayor severidad (`critical` > `restricted` > `depot`).

## 5. Datos en vivo frente a datos tardíos

| Clasificación | Condición | Histórico | Estado | Alertas |
|---|---|---|---|---|
| **Duplicado** | Ya existe `(vehicle_id, recorded_at)` | Ignorado (`ON CONFLICT`) | Sin cambios | No |
| **Tardío** | `recorded_at ≤ last_seen_at` | Se guarda | Sin cambios (no retrocede) | No |
| **Nuevo diferido** | `recorded_at > last_seen_at` pero `received_at − recorded_at > LIVE_THRESHOLD_S` (120 s) | Se guarda | Se actualiza | **No en vivo** |
| **En vivo** | `recorded_at > last_seen_at` y diferido ≤ 120 s | Se guarda | Se actualiza | Sí |

Este cuadro resuelve la historia H2: un dispositivo que estuvo 40 minutos offline actualiza el histórico y su posición más reciente, pero no dispara una alerta "ahora" por algo que ocurrió hace 40 minutos.

## 6. Política de alertas (`AlertPolicy`, dominio puro; ver [domain-design.md](../03-architecture/domain-design.md))

`PROLONGED_STOP_IN_CRITICAL_ZONE` se genera cuando:
1. El vehículo está `stopped` con una detención abierta.
2. La zona actual es `critical`.
3. `now_evento − stopped_since ≥ STOP_ALERT_MINUTES` (20 por defecto; 2 en modo demo).
4. El punto que lo evalúa es **en vivo**, o lo evalúa el sweeper con `last_received_at` reciente.
5. No existe ya una alerta para esa detención (garantizado por `UNIQUE (alert_type, stop_id)`).

Severidad: `critical`. El mensaje legible lo genera el servidor a partir de datos estructurados (nunca se pasa texto libre del dispositivo).

## 7. Sweeper (cada 30 s)

- **Offline:** `last_received_at < now() − OFFLINE_AFTER_MINUTES` y estado distinto de `offline` → `offline` + evento.
- **Detenciones prolongadas sin puntos nuevos** (el teléfono reduce el muestreo al estar detenido): aplica la política de alertas con la hora actual.
- Exclusión mutua entre instancias con `pg_try_advisory_lock`.

## 8. Eventos emitidos

| Evento | Cuándo | Nota |
|---|---|---|
| `vehicle.state-changed.v1` | Cada vez que `vehicle_state` cambia (posición, estado o zona) | `fleet-api` los agrega por segundo antes de enviarlos al navegador (ADR-006) |
| `alerts.v1` | Al crear una alerta | Sin agregación |
| `telemetry.raw.dlq.v1` | Mensaje inválido | Headers: `error.stage`, `error.reason`, `original.partition`, `original.offset` |

## 9. Configuración

| Variable | Defecto |
|---|---|
| `STOP_SPEED_KMH`, `STOP_RADIUS_M`, `STOP_MIN_SECONDS` | 3, 30, 60 |
| `STOP_EXIT_SPEED_KMH`, `STOP_EXIT_RADIUS_M` | 5, 50 |
| `STOP_ALERT_MINUTES` | 20 |
| `OFFLINE_AFTER_MINUTES` | 5 |
| `LIVE_THRESHOLD_S` | 120 |
| `SWEEP_INTERVAL_S` | 30 |
| `CONSUMER_MAX_RECORDS`, `CONSUMER_TIMEOUT_MS` | 500, 200 |

## 10. Casos de prueba obligatorios

Dominio (unitarias, con reloj falso): entrada y salida de detención con histéresis, ruido de GPS, precisión mala, alerta en el minuto exacto, alerta única, dato tardío, dato diferido, orden invertido dentro de un lote, zona solapada.

Integración (Kafka y TimescaleDB reales): mensaje duplicado, mensaje inválido → DLQ, reinicio del procesador a mitad de lote sin pérdidas ni duplicados, caída de la base de datos → pausa y reanudación.
