# Tasks

> Prueba primero y vista fallar por aserción en cada tarea (AUD-011). Verificación en el dispositivo y el navegador reales al final (AUD-014).

## 1. Móvil

- [x] 1.1 Puertos de rol (`PointSink`, `PendingCounter`, `BatchOutbox`, `QueueMaintenance`) implementados por `DriftPointQueue`; consumidores y *fakes* ajustados; `quarantine` sustituido por `ack`. Verificar con `make mobile-test` en verde y sin cambios de comportamiento.
- [x] 1.2 `SyncStatusStore` y la tabla `sync_status` (esquema 2 con migración). Pruebas:
  - el motor carga `last_success_at` al recuperar y lo guarda tras un éxito;
  - la migración de 1 a 2 conserva los puntos pendientes;
  - una prueba de widget muestra el último sync tras reiniciar.
- [x] 1.3 Temporizador y ciclo de vida en `SyncController`. Pruebas con reloj falso: `start()` dispara cada 15 s, `stop()` detiene y `onResumed()` sincroniza.
- [x] 1.4 `build.gradle.kts`: release en CI sin keystore → `GradleException`. Verificar con `CI=true ./gradlew assembleDevRelease` (falla con el mensaje) y con el build `dev` de depuración en local (compila).

## 2. Dashboard

- [x] 2.1 `useFleetStream` con `onSessionLost` y `parse` seguro; `App` vuelve al login. Pruebas:
  - un `401` al reabrir llama a `onSessionLost`;
  - un error de red sigue reintentando;
  - el JSON inválido se ignora;
  - `App` muestra el login tras la sesión perdida.

  Verificar con `make dashboard-test`.

## 3. Verificación final

- [x] 3.1 `make mobile-test`, `make dashboard-test`, `flutter build apk --flavor dev --debug` y `openspec validate app-hardening --strict`.
- [x] 3.2 Comprobaciones reales (AUD-014):
  - en el emulador, la hora del último sync sigue tras cerrar y abrir la app;
  - en el navegador, tras borrar la cookie de sesión y reiniciar `fleet-api`, el dashboard vuelve al login.

  Registrar los resultados en `verification.md`.

## Workflow follow-up

- `/review` en una sola ronda; se corrigen los bloqueantes y mayores; archivar y un solo commit.
