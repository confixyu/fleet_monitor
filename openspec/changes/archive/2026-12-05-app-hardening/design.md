# Design

## Context

Deuda menor de `mobile-app` (DM1, DM2, DM5 y DM8) y de `operator-dashboard` (D3), que el usuario pidió adelantar. No hay cambios de backend.

## Goals / Non-Goals

**Goals:** cerrar esa deuda con el menor cambio posible y con prueba primero.

**Non-Goals:** el resto de la deuda.

## Decisions

1. **Último sync:**
   - Tabla drift `sync_status` (una fila, `last_success_at`), versión 2 del esquema con `MigrationStrategy.onUpgrade` que la crea.
   - Puerto `SyncStatusStore` (`load`, `save`) en el dominio.
   - El `SyncEngine` la carga en `recover()` y la guarda tras cada éxito.
2. **Keystore:** en `build.gradle.kts`, si `System.getenv("CI") == "true"` y no hay `ANDROID_KEYSTORE_PATH`, la comprobación se hace en `gradle.taskGraph.whenReady` cuando el grafo contiene alguna tarea de release (no en el bloque `release`, para no romper los builds de depuración con `CI=true`) y lanza `GradleException` con el motivo. Se verifica ejecutando `assembleRelease` con `CI=true` sin keystore.
3. **Puertos de rol:**
   - `DriftPointQueue` implementa los cuatro puertos.
   - Cada consumidor (`PointRecorder`, `SyncEngine` y `SyncController`) recibe solo el que usa.
   - `quarantine(batchId)` desaparece; el motor llama `ack(accepted: [], rejected: todos)`.
   - Los *fakes* se ajustan.
4. **Temporizador:** `SyncController` expone `start()` y `stop()` (temporizador de 15 s) y `onResumed()`. `HomeScreen` los llama en `initState`, `dispose` y en el cambio de ciclo de vida, sin lógica propia.
5. **Dashboard:**
   - `useFleetStream` recibe un callback `onSessionLost`. Cuando la fuente pasa a `CLOSED`, antes de recrearla consulta `fetchMe`: si devuelve `null` (`401`), llama a `onSessionLost`, y `App` limpia el estado y muestra el login.
   - `parse` envuelto en `try/catch`, con `console.warn` sin el contenido.

## Risks / Trade-offs

- **[Riesgo] La migración de drift en dispositivos con la versión 1.** → `onUpgrade` crea la tabla; prueba de migración de 1 a 2 con base en memoria.
- **[Compromiso] Una consulta extra a `/v1/auth/me` en cada reconexión del flujo.** → Es barata y solo ocurre tras un corte.

## Migration Plan

Esquema drift 2, aditivo. Sin cambios de servidor.
