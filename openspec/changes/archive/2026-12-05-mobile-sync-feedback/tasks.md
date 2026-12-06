# Tasks

> Prueba primero y vista fallar por aserción (AUD-011). Verificación en el emulador (AUD-014).

## 1. Implementación

- [x] 1.1 `SyncReport` y `sync()` que lo devuelve. Pruebas del motor:
  - sin pendientes → `nothingPending`;
  - 3 aceptados → `sent` con `accepted=3` (también sumando varios lotes);
  - `RetryLater` → `retryLater`;
  - `Unauthorized` → `unauthorized`;
  - un ciclo en curso devuelve el mismo informe.
- [x] 1.2 `SyncController` (`syncing` y `syncNow` con informe), `syncReportText` y `HomeScreen`. Pruebas de widget:
  - "Sincronizando…" deshabilitado durante el envío;
  - los avisos "Nada pendiente", "3 puntos enviados" y "Sin conexión, se reintentará";
  - las sincronizaciones automáticas no muestran avisos.

## 2. Verificación

- [x] 2.1 `make mobile-test`, `flutter build apk --flavor dev --debug` y `openspec validate mobile-sync-feedback --strict`. En el emulador: pulsar con 0 pendientes muestra "Nada pendiente", y tras mover la posición y pulsar, "N puntos enviados". Registrar el resultado en `verification.md`.

## Workflow follow-up

- `/review` en una sola ronda, archivar y un solo commit.
