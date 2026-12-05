# Estrategia offline-first de la app del conductor

> Estrategia offline-first de la app del conductor. Decisiones en [ADR-010](../02-adr/ADR-010-app-movil-flutter.md) y [ADR-011](../02-adr/ADR-011-ingesta-https-por-lotes.md); seguridad en [SECURITY.md](../04-security/SECURITY.md) (controles M1–M7).

## 1. Principio central: escribir primero en local, siempre

**Todo punto capturado se escribe primero en SQLite, haya red o no.** Enviar es un proceso aparte que vacía esa cola. Consecuencias:

- Hay **un solo camino de código**: estar offline es simplemente que la cola crece.
- Un cierre de la app o un reinicio nunca pierde puntos ya capturados.
- La sincronización es idempotente: reenviar es seguro porque cada punto lleva su `event_id` (UUIDv7) desde el origen.

Es el patrón *outbox* aplicado al dispositivo.

## 2. Arquitectura de la app

```mermaid
flowchart LR
  subgraph presentation["presentation"]
    UI["Pantalla: estado de captura,<br/>pendientes, último sync"]
  end
  subgraph domain["domain (Dart puro)"]
    SE["SyncEngine"]
    RP["RetryPolicy<br/>backoff + jitter"]
    TP["TelemetryPoint / Batch"]
  end
  subgraph data["data"]
    LOC["LocationService<br/>(primer plano)"]
    Q[("Cola SQLite<br/>drift")]
    HTTP["IngestionClient<br/>timeout + gzip"]
    SEC["SecureStore<br/>token del dispositivo"]
  end

  LOC -->|"punto"| Q
  SE -->|"tomar lote"| Q
  SE --> RP
  SE --> HTTP
  HTTP --> SEC
  UI --> SE
  UI --> Q
```

`SyncEngine` recibe por inyección el reloj, el repositorio de la cola, el cliente HTTP y el monitor de conectividad: se prueba completo sin dispositivo.

## 3. Modelo de la cola local

```sql
CREATE TABLE pending_points (
  event_id     TEXT PRIMARY KEY,   -- UUIDv7
  recorded_at  TEXT NOT NULL,      -- ISO 8601 UTC
  lat REAL NOT NULL, lon REAL NOT NULL,
  accuracy_m REAL, speed_kmh REAL, heading_deg REAL, battery_pct INTEGER,
  status       TEXT NOT NULL DEFAULT 'pending',  -- pending | in_flight | quarantined
  batch_id     TEXT,               -- lote en vuelo
  attempts     INTEGER NOT NULL DEFAULT 0,
  updated_at   TEXT NOT NULL
);
CREATE INDEX pending_by_status_time ON pending_points(status, recorded_at);
```

## 4. Máquina de estados de un punto

```mermaid
stateDiagram-v2
  [*] --> pending: capturado (INSERT local)
  pending --> in_flight: el SyncEngine lo incluye en un lote
  in_flight --> [*]: 202 y aceptado → se BORRA (minimización, M4)
  in_flight --> quarantined: 202 y rechazado, o 422 (no se reintenta)
  in_flight --> pending: timeout / 5xx / 429 / sin red → backoff
  in_flight --> pending: al abrir la app, lotes in_flight de hace más de 2 min
  quarantined --> [*]: se descarta tras 7 días (se reporta en un log local)
```

## 5. Protocolo de sincronización

| Paso | Regla |
|---|---|
| Disparadores | Conectividad recuperada, temporizador (15 s), app vuelve a primer plano, después de capturar si hay ≥ 50 pendientes |
| Exclusión | Un solo ciclo de sync a la vez (candado en memoria) |
| Selección | Hasta 500 puntos `pending`, los más antiguos primero, en una transacción que los marca `in_flight` con un `batch_id` nuevo |
| Envío | `POST /v1/telemetry/batches`, gzip, `Idempotency-Key: batch_id`, timeout de 15 s |
| `202` | Borrar los `accepted`; marcar `rejected` como `quarantined`; si quedan pendientes, continuar de inmediato con el siguiente lote |
| `422` | Lote completo a `quarantined` (es un error de la app: se registra para diagnóstico) |
| `401` | Pausar el sync y mostrar "dispositivo no autorizado"; los puntos se conservan |
| `429` / `503` | Volver a `pending`; esperar `Retry-After` |
| `5xx` / timeout / sin red | Volver a `pending`; backoff exponencial con jitter completo: base 2 s, máximo 5 min |
| Vaciado tras reconectar | Lotes consecutivos hasta vaciar la cola: en un minuto se envía lo de horas |

## 6. Casos borde

| Caso | Tratamiento |
|---|---|
| App cerrada a mitad de un envío | Al abrir, los `in_flight` viejos vuelven a `pending`; si el servidor ya los tenía, el reenvío es un duplicado inofensivo |
| El servidor recibió el lote pero la respuesta se perdió | Reenvío idéntico → `202`; el procesador lo deduplica (H3) |
| Reloj del teléfono desfasado | Se envía `device_sent_at`; el servidor guarda `received_at` y rechaza fechas futuras (`future_timestamp`) |
| Más de 24 h sin red | La cola guarda como máximo 24 h, la misma ventana que acepta el servidor (RNF-05; más antiguo → `too_old`). Lo que supera esa ventana se descarta, empezando por lo más antiguo, y la UI lo avisa |
| Token vencido mientras estaba offline | Los puntos siguen encolándose; el sync se reanuda al re-aprovisionar |
| Batería baja | Muestreo adaptativo: menos frecuencia si está detenido; filtro por distancia mínima |
| Precisión mala del GPS | Se envía igual con `accuracy_m`; el procesador decide (no mueve el ancla de detención) |

## 7. Captura de ubicación

- **Primer plano** (Won't: segundo plano). Intervalo configurable (5 s por defecto) y filtro de distancia mínima (10 m).
- Permiso de ubicación precisa solo en uso. Si se niega, la UI lo explica y no captura.
- **Evolución documentada:** servicio en primer plano con notificación persistente en Android y permiso "Siempre" con modos de fondo en iOS.

## 8. Seguridad en el dispositivo

| Control | Implementación |
|---|---|
| M1 | Token del dispositivo en almacenamiento seguro (Keychain / Keystore) |
| M2 | Flavor `prod`: solo HTTPS. Flavor `dev`: HTTP en claro solo hacia el host de desarrollo |
| M3 | `android:allowBackup="false"`: la cola con ubicaciones no sale en respaldos |
| M4 | Puntos borrados tras confirmación del servidor |
| M5 | Release ofuscado, sin logs de coordenadas |
| M6 (Should) | SQLite cifrado (SQLCipher) con clave en Keystore/Keychain |

## 9. Experiencia de usuario

Una sola pantalla con: estado de captura (activa/pausada), indicador de red, **puntos pendientes**, **último sync exitoso**, y botón "Sincronizar ahora". El conductor no tiene que hacer nada para que funcione.

## 10. Pruebas

| Prueba | Tipo |
|---|---|
| Cola: insertar, tomar lote, marcar, borrar, recuperar `in_flight` | Integración sobre SQLite real |
| `SyncEngine`: cada fila de la tabla del §5 | Unitarias con reloj, red y cliente falsos |
| `RetryPolicy`: límites y jitter dentro del rango | Unitarias |
| Serializador: el lote valida contra `contracts/telemetry-batch.v1` | Contrato |
| Modo avión 10 min → reconexión → contador en 0 → servidor con todos los puntos sin duplicados (H6) | Manual, en la demo |
