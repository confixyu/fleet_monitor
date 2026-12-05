# Tasks

> Las rutas son relativas a `apps/mobile/`. En cada tarea se escribe primero la prueba y se ve fallar por una aserción (AUD-011). Ninguna tarea supera las 300 líneas de cambio, sin contar el código generado por `flutter create` ni por drift.

## 1. Proyecto

- [x] 1.1 `flutter create` (org `co.fleetmonitor`, plataformas Android e iOS) y añadir las dependencias aprobadas en sus versiones exactas. `analysis_options.yaml` estricto, `.flutter-version` con 3.47.9 y `mobile-test` en el `Makefile` (`dart format --set-exit-if-changed .`, `flutter analyze`, `flutter test`). Verificar con `make mobile-test` en verde con una prueba de humo.

## 2. Dominio

- [x] 2.1 `RetryPolicy`: backoff exponencial con jitter completo (base 2 s, tope 5 min) que respeta `Retry-After`. Pruebas con `Random` inyectado: los límites, el tope y que `Retry-After` manda.
- [x] 2.2 `SyncEngine` con puertos y *fakes*. Pruebas:
  - 1.200 pendientes producen tres lotes de 500, 500 y 200, en orden;
  - `Accepted` borra los aceptados y pone en cuarentena los rechazados;
  - `Rejected` (422) pone el lote en cuarentena y no lo reenvía;
  - `Unauthorized` pausa sin perder puntos;
  - `RetryLater` devuelve a `pending` y no reintenta antes de la espera;
  - dos disparos simultáneos ejecutan un solo ciclo;
  - al iniciar, todos los `in_flight` vuelven a `pending`;
  - los puntos de más de 24 h se descartan y se cuentan.

## 3. Datos

- [x] 3.1 `DriftPointQueue` con la tabla `pending_points` y su índice. Pruebas con drift en memoria: orden por `recorded_at`, transiciones de estado, `recoverInFlight`, `dropOlderThan` y purga de la cuarentena a 7 días.
- [x] 3.2 `HttpIngestionGateway` y el serializador del lote. Pruebas con `MockClient` del paquete `http`:
  - cabeceras `Authorization`, `Idempotency-Key`, `Content-Encoding: gzip`;
  - cuerpo descomprimido igual al lote y sin `vehicle_id`;
  - mapeo de `202`, `422`, `401`, `429`/`503` con `Retry-After`, otros `5xx`, timeout y error de red.

  Prueba de contrato: el lote serializado solo usa los campos de `contracts/telemetry-batch.v1.schema.json` e incluye los obligatorios.
- [x] 3.3 `SecureTokenStore` y `GeolocatorLocationSource` (intervalo de 5 s, 10 m). Prueba: el token no se escribe en la base de datos local.

## 4. Presentación

- [x] 4.1 Proveedores de Riverpod (raíz de composición), pantalla de token y pantalla principal (captura, pendientes, último sync, avisos de permiso denegado, no autorizado y puntos descartados). Pruebas de widget: sin token se muestra la configuración; "37 pendientes" y la hora del último sync; el aviso de permiso denegado.

## 5. Plataforma y CI/CD

- [x] 5.1 Android: flavors `dev` y `prod`, `network_security_config` por flavor, `allowBackup="false"`, permisos solo en primer plano y firma por variables de entorno. iOS: `NSAllowsLocalNetworking` y la descripción de ubicación. Verificar con `flutter build apk --flavor dev --debug` y revisando los manifiestos combinados.
- [x] 5.2 `fastlane/Appfile`, `fastlane/Fastfile` (lanes `android beta` y `android artifact`), `Gemfile` y `Gemfile.lock` (`bundle lock`). Verificar con `bundle exec fastlane lanes` usando gems en `vendor/bundle`.
- [x] 5.3 `.github/workflows/mobile-ci.yml` y `mobile-release.yml` con `permissions: contents: read`, acciones fijadas por SHA (verificadas con `git ls-remote`) y keystore borrado con `if: always()`. Verificar con `actionlint` si está instalado, o revisando el YAML.

## 6. Verificación final

- [x] 6.1 Ejecutar y mostrar `make mobile-test`, `flutter build apk --flavor dev --debug`, `bundle exec fastlane lanes` y `openspec validate mobile-app --strict`, todo en verde.
- [x] 6.2 Escenario manual con `make up` y un emulador Android: configurar el token de un dispositivo semilla, capturar con la red del emulador cortada (los pendientes crecen), reactivar la red (la cola se vacía) y comprobar en la base de datos que llegaron todos los puntos sin duplicados. Registrar el resultado en `verification.md`.

## Workflow follow-up

- `/review` en una sola ronda: `architecture-guardian` (Opus), y `streaming-resilience-reviewer` y `security-reviewer` (Sonnet). Se corrigen los hallazgos bloqueantes y mayores; los menores quedan como deuda en `review.md`.
- `/audit-entry` para cada defecto de la IA, `/openspec-archive-change` y un solo commit.
