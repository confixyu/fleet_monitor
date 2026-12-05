# Flujos principales

> Diagramas de secuencia de los flujos que más importan para la corrección y la resiliencia. Nombres de endpoints, tópicos y eventos según [api.md](../05-data/api.md) y [contracts/](../../contracts/README.md).

## F1. Ingesta de un lote

```mermaid
sequenceDiagram
  autonumber
  participant D as Dispositivo / k6
  participant I as ingestion
  participant K as Kafka

  D->>I: POST /v1/telemetry/batches (Bearer JWT, gzip, Idempotency-Key)
  I->>I: Verificar JWT (EdDSA, exp, aud, iss) → device_id, vehicle_id
  alt token inválido
    I-->>D: 401
  end
  I->>I: Leer cuerpo contando bytes (≤ 1 MB tras descomprimir)
  alt demasiado grande
    I-->>D: 413
  end
  I->>I: Validar contra el contrato (estructura, ≤ 500 puntos, sin campos extra)
  alt lote malformado
    I-->>D: 422
  end
  I->>I: Validar cada punto (rangos, fecha no futura) → aceptados / rechazados
  I->>K: Publicar aceptados en telemetry.raw.v1 (clave vehicle_id, acks=all)
  alt Kafka no disponible
    I-->>D: 503 + Retry-After (el dispositivo reintenta; su cola local es el buffer)
  else publicado
    I-->>D: 202 {accepted: [...], rejected: [{event_id, reason}]}
  end
```

**Puntos clave:** el `vehicle_id` sale del token; la ingesta no toca la base de datos; un duplicado se acepta (`202`) y lo neutraliza el procesador.

## F2. Procesamiento de un lote de Kafka

```mermaid
sequenceDiagram
  autonumber
  participant K as Kafka
  participant P as processor
  participant DB as PostgreSQL (PostGIS)

  K->>P: getmany() (lote de mensajes de una o varias particiones)
  P->>P: Deserializar y validar; inválidos → telemetry.raw.dlq.v1
  P->>DB: INSERT telemetry_points ... ON CONFLICT DO NOTHING (por lotes)
  P->>DB: Zonas de todos los puntos del lote (una consulta: ST_Covers sobre el índice GiST)
  loop por vehículo, en orden de recorded_at
    P->>DB: Leer vehicle_state (FOR UPDATE; caché por lote)
    alt recorded_at ≤ last_seen_at (dato tardío o duplicado)
      P->>P: Solo histórico; no cambia el estado
    else punto nuevo
      P->>P: VehicleTracking.apply(): moving / stopped (stopped_since)
      P->>P: AlertPolicy: ¿detención prolongada en zona crítica? (solo si el punto es "en vivo")
    end
  end
  P->>DB: UPSERT vehicle_state (solo si avanza) + stops + alerts + INSERT outbox ON CONFLICT (event_id) DO NOTHING (una transacción)
  P->>K: Commit de offsets (después del commit de la base de datos)
  P-->>K: OutboxRelay: publica vehicle.state-changed.v1 y alerts.v1 (acks=all) y marca published_at
```

Las zonas no se cargan en memoria: PostGIS las resuelve por lote, así que un cambio en `fleet.zones` surte efecto sin reiniciar el procesador. Los eventos no se publican dentro del lote: se guardan en `fleet.outbox` en la misma transacción que el estado, y el *relay* (cada `OUTBOX_RELAY_INTERVAL_S`, hasta `OUTBOX_BATCH` filas por `seq`, bajo un *advisory lock*) los envía a Kafka al menos una vez. Si Kafka cae, el consumo de telemetría sigue y el outbox actúa de buffer.

**Si el proceso muere** antes del commit, Kafka reentrega el lote: los `INSERT` idempotentes, el estado monótono y el `event_id` determinista del outbox hacen que reprocesar no tenga efectos dobles. Detalle en [stream-processing.md](../05-data/stream-processing.md).

## F3. Sweeper periódico (offline y detenciones prolongadas)

Un vehículo detenido puede reducir su frecuencia de envío, y uno sin red no envía nada: las alertas y el estado `offline` no pueden depender solo de que llegue un punto nuevo.

```mermaid
sequenceDiagram
  autonumber
  participant T as Temporizador (cada SWEEP_INTERVAL_S)
  participant P as processor (sweeper)
  participant DB as PostgreSQL
  participant R as OutboxRelay
  participant K as Kafka

  T->>P: tick
  P->>DB: BEGIN; pg_try_advisory_xact_lock (si no lo consigue, salta el ciclo)
  P->>DB: Candidatos FOR UPDATE SKIP LOCKED: last_received_at < now() − OFFLINE_AFTER_MINUTES y status ≠ offline; stopped en zona crítica, stopped_since ≤ now() − STOP_ALERT_MINUTES, sin alerta, con datos recientes
  P->>P: VehicleTracking.sweep() → evaluate_alerts() privado (decide el agregado)
  P->>DB: UPDATE vehicle_state, INSERT alerts (único por detención) e INSERT outbox; COMMIT
  P->>DB: DELETE de outbox publicado hace más de OUTBOX_RETENTION_HOURS
  R->>DB: Leer pendientes por seq (published_at IS NULL)
  R->>K: vehicle.state-changed.v1 (offline) y alerts.v1
  R->>DB: UPDATE published_at
```

Con varias instancias del procesador, el sweeper toma un *advisory lock* de PostgreSQL para que solo una lo ejecute en cada tick. Los eventos se escriben en el outbox en la misma transacción que el cambio de estado; los publica el *relay*, no el sweeper.

## F4. Tiempo real en el dashboard

```mermaid
sequenceDiagram
  autonumber
  participant B as Navegador
  participant N as nginx
  participant A as fleet-api
  participant K as Kafka

  B->>N: POST /v1/auth/login (email, contraseña)
  N->>A: proxy
  A-->>B: 204 + Set-Cookie: session (HttpOnly, Secure, SameSite=Strict)
  B->>N: GET /v1/stream (EventSource, la cookie viaja sola)
  N->>A: proxy sin buffering
  A-->>B: event: snapshot (estado de toda la flota)
  loop continuamente
    K->>A: vehicle.state-changed.v1 (miles por segundo)
    A->>A: Guardar el último estado por vehículo
    A-->>B: event: vehicles.updated (cada 1 s, solo los cambios)
    K->>A: alerts.v1
    A-->>B: event: alert.created (inmediato, con id)
    A-->>B: event: heartbeat (cada 15 s)
  end
  Note over B,A: Si se corta, EventSource reconecta con Last-Event-ID → nuevo snapshot + alertas posteriores
```

## F5. Sincronización offline del móvil

```mermaid
sequenceDiagram
  autonumber
  participant G as GPS
  participant Q as Cola SQLite (drift)
  participant S as SyncEngine
  participant I as ingestion

  loop cada 5 s
    G->>Q: INSERT punto (pending, event_id UUIDv7)
  end
  Note over Q: Sin red: la cola crece (modo avión)
  S->>S: Disparador: red recuperada / temporizador / app en primer plano
  S->>Q: Tomar hasta 500 puntos pending más antiguos → in_flight
  S->>I: POST /v1/telemetry/batches (gzip, Idempotency-Key = batch_id)
  alt 202
    I-->>S: accepted / rejected
    S->>Q: Borrar aceptados; rechazados → quarantined
  else 5xx / timeout / sin red
    S->>Q: in_flight → pending; backoff con jitter (respeta Retry-After)
  else 401
    S->>S: Pausar sync y pedir re-aprovisionamiento; los puntos siguen en cola
  end
```

Los puntos que llegan tarde los maneja F2 como datos tardíos: entran al histórico sin generar alertas en vivo.

## F6. Pregunta al agente

```mermaid
sequenceDiagram
  autonumber
  participant B as Navegador
  participant AG as agent
  participant L as LLM
  participant A as fleet-api

  B->>AG: POST /v1/chat {message} (cookie de sesión)
  AG->>AG: Verificar sesión, límite de tasa por operador
  AG->>L: system + pregunta + herramientas (timeout, breaker)
  L-->>AG: tool_call find_stopped_vehicles(min_minutes=20, zone_type="critical")
  AG-->>B: event: tool_call
  AG->>A: GET /v1/vehicles/stopped?min_minutes=20&zone_type=critical<br/>(Bearer = token del operador, timeout 3 s, breaker)
  A-->>AG: JSON tipado
  AG->>L: resultado de la herramienta (marcado como datos)
  L-->>AG: respuesta final
  AG-->>B: event: token ... event: done
```

El agente reenvía el token del operador a `fleet-api` (actúa *en nombre de* él): la autorización la decide `fleet-api`, no el agente.

## F7. Degradación: el LLM no responde

```mermaid
sequenceDiagram
  autonumber
  participant B as Navegador
  participant AG as agent
  participant CB as Breaker (LLM)
  participant L as LLM

  B->>AG: POST /v1/chat
  AG->>CB: llamar
  alt circuito cerrado
    CB->>L: petición (timeout 20 s)
    L--xCB: timeout (5.º fallo consecutivo)
    CB->>CB: → ABIERTO (30 s)
    AG-->>B: event: error {code: "assistant_unavailable"}
  else circuito abierto
    CB-->>AG: CircuitOpenError (inmediato)
    AG-->>B: event: error {code: "assistant_unavailable"} en < 1 s
  end
  Note over B: El mapa y las alertas siguen por SSE desde fleet-api
```
