# Proposal

## Why

Las revisiones de `mobile-app` y `operator-dashboard` dejaron deuda menor que afecta al uso real de las apps:
- **Móvil, último sync:** la hora del último envío correcto se pierde al reiniciar la app.
- **Móvil, firma del release:** sin keystore, el release se firma con la clave de depuración, también en CI.
- **Móvil, arquitectura:** la cola expone 9 métodos a quien solo necesita uno, y el temporizador de sincronización vive en un widget.
- **Dashboard:** una sesión vencida deja el flujo en vivo reintentando cada 30 s en vez de volver al login, y un mensaje mal formado del flujo lanza una excepción no controlada.

El usuario pidió adelantar estos pendientes (deuda DM1, DM2, DM5 y DM8 de `mobile-app`, y D3 de `operator-dashboard`).

## What Changes

- **Móvil:**
  - **Último sync persistente:** la hora del último envío correcto se guarda en la base local y se muestra tras reiniciar la app.
  - **Release sin keystore:** `build.gradle.kts` falla el build de release si `CI=true` y no hay keystore; en local sigue firmando con la clave de depuración.
  - **Puertos de rol:** `PointQueue` se divide en `PointSink` (`enqueue`), `PendingCounter` (`pendingCount`), `BatchOutbox` (`takeBatch`, `ack`, `release`) y `QueueMaintenance` (`recoverInFlight`, `dropOlderThan`, `purgeQuarantine`), con un solo adaptador `DriftPointQueue`. La cuarentena de lote se expresa con `ack`.
  - **Temporizador:** el de 15 s y el disparo al volver a primer plano pasan de `HomeScreen` a `SyncController`, que los arranca y detiene; el widget solo muestra el estado.
- **Dashboard:**
  - **Sesión vencida:** un `401` del flujo en vivo (`/v1/stream`), detectado al reabrirlo, cierra la sesión local y vuelve al login.
  - **Mensajes mal formados:** un `JSON.parse` fallido en los *listeners* se ignora y se registra en la consola, sin datos del mensaje.

**Fuera de alcance:** otra deuda menor de los `review.md`, el release de iOS y SQLCipher.

**Dependencias nuevas:** ninguna.

## Capabilities

### New Capabilities

(ninguna)

### Modified Capabilities

- `offline-telemetry-sync`: la hora del último sync correcto sobrevive al reinicio.
- `mobile-delivery-pipeline`: el release en CI exige el keystore.
- `operator-dashboard`: una sesión vencida vuelve al login.

## Impact

- **Móvil:** `apps/mobile/lib/**` (puertos, motor, controladores y pantalla), su base drift (versión 2 del esquema, con una migración que añade una tabla de estado) y `android/app/build.gradle.kts`.
- **Dashboard:** `apps/dashboard/src/realtime/` y `App.tsx`.
- **Backend:** sin cambios.
