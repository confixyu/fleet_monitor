# Proposal

## Why

La prueba pide una **app móvil del conductor offline-first**: envía coordenadas, las guarda en SQLite si se pierde la red y las sincroniza en bloque al reconectar. También pide **archivos de CI/CD móvil** (Fastlane y GitHub Actions). La ingesta por lotes ya existe (`POST /v1/telemetry/batches`); falta el cliente que la usa.

Es el change 6 del orden de entrega (`docs/01-problem/requirements.md` §6), adelantado para hacerse en paralelo con `operator-dashboard`, porque solo depende de la ingesta. Implementa:
- **Requisitos:** RF-40 a RF-44, RF-55 y RNF-05.
- **Controles:** M1 a M5; S2 y S5 en los workflows móviles.
- **Decisiones que aplica:** ADR-010 (Flutter, drift y Riverpod), ADR-011 (ingesta HTTPS por lotes) y ADR-017 (token del dispositivo). El diseño detallado ya está en `docs/07-mobile/offline-first.md` y `mobile-cicd.md`.

## What Changes

- **`apps/mobile` (nuevo):** app Flutter con tres capas.
  - **`domain`** (Dart puro): `TelemetryPoint`, `RetryPolicy` (backoff exponencial con jitter completo, base 2 s, tope 5 min, respeta `Retry-After`) y `SyncEngine`, con reloj, cola y cliente inyectados.
  - **`data`:** cola SQLite con drift (`pending → in_flight → borrado | pending | quarantined`), cliente HTTP (gzip, `Idempotency-Key`, timeout de 15 s), captura de ubicación en primer plano y token en almacenamiento seguro.
  - **`presentation`:** pantalla de configuración del token del dispositivo y pantalla principal con el estado de la captura, los puntos pendientes y el último sync correcto.
- **Seguridad del dispositivo:** token solo en Keychain/Keystore (M1); HTTP en claro solo en el flavor `dev` de Android y solo hacia el host de desarrollo (M2); `allowBackup="false"` (M3); puntos borrados tras la confirmación (M4); release ofuscado y sin logs de coordenadas (M5).
- **CI/CD:**
  - `.github/workflows/mobile-ci.yml`: formato, análisis, pruebas y build `dev` en cada PR que toca `apps/mobile/**` o `contracts/**`.
  - `.github/workflows/mobile-release.yml`: con un tag `mobile-v*` o a mano, build Android `prod` firmado y ofuscado con Fastlane; sube a Google Play si hay credenciales y, si no, deja el AAB como artefacto. Environment `mobile-release` con aprobación manual.
  - `apps/mobile/fastlane/` (`Appfile`, `Fastfile` con las lanes `android beta` y `android artifact`) y `Gemfile` con su `Gemfile.lock`.
- **`Makefile`:** `mobile-test` ejecuta `dart format --set-exit-if-changed`, `flutter analyze` y `flutter test`.

**Fuera de alcance**, recortado a lo que pide la prueba:
- La lane de iOS (`match` y TestFlight) y los flavors nativos de iOS: exigen cuentas de Apple y un esquema de Xcode por flavor. iOS compila con la configuración por defecto, que en ATS ya solo permite HTTPS, más `NSAllowsLocalNetworking` para el simulador.
- La ubicación en segundo plano (Won't).
- SQLCipher (M6, Should).
- `connectivity_plus`: el temporizador de 15 s y la vuelta a primer plano bastan para detectar que volvió la red.
- El muestreo adaptativo por batería.
- La ejecución real de los workflows en GitHub y la publicación en tiendas.

**Riesgos y casos borde:**
- **Cierre de la app durante un envío:** al abrir, todos los `in_flight` vuelven a `pending`. El reenvío es inofensivo porque el servidor deduplica por `event_id`.
- **Respuesta perdida:** el reenvío del mismo lote da `202` y el procesador lo deduplica.
- **Más de 24 h sin red:** la cola descarta lo más antiguo que el servidor ya no aceptaría (`too_old`) y la UI lo avisa.
- **Errores `4xx` de validación:** el lote va a `quarantined` y no se reintenta en bucle. Un `401` pausa el sync sin perder puntos.
- **Token del dispositivo:** se pega en la pantalla de configuración. Nunca va en el código, en `--dart-define` ni en SQLite.

**Revisores:** `architecture-guardian`, `streaming-resilience-reviewer` (`SyncEngine`) y `security-reviewer` (almacenamiento seguro, red, workflows y dependencias).

**Dependencias nuevas, que requieren tu aprobación** (versiones vigentes en pub.dev y rubygems, compatibles con Dart 3.13.7 y Flutter 3.47.9):
- **Ejecución:** `drift` 2.35.4 y `drift_flutter` 0.3.1 (cola SQLite, ADR-010), `flutter_riverpod` 3.5.0 (estado, ADR-010), `geolocator` 14.1.2 (ubicación en primer plano), `flutter_secure_storage` 11.2.0 (token en Keychain/Keystore, M1), `http` 1.6.0 (cliente de ingesta) y `uuid` 4.6.0 (UUIDv7 de `event_id` y `batch_id`).
- **Desarrollo:** `drift_dev` 2.35.3 y `build_runner` 2.17.1 (generación del código de drift) y `flutter_lints` 6.0.0 (análisis).
- **Ruby, solo en `apps/mobile`:** `fastlane` 2.242.0, fijada en `Gemfile.lock`. El lockfile se resuelve con `bundle lock`, sin instalar fastlane de forma global.
- **Acciones de GitHub:** `actions/checkout`, `subosito/flutter-action`, `ruby/setup-ruby` y `actions/upload-artifact`, fijadas por SHA (S5).

## Capabilities

### New Capabilities

- `driver-location-capture`: captura de la posición en primer plano y configuración segura del token del dispositivo.
- `offline-telemetry-sync`: cola local SQLite y sincronización por lotes con reintentos, sin pérdidas ni duplicados.
- `mobile-delivery-pipeline`: CI de la app en cada PR y release Android firmado y ofuscado con Fastlane.

### Modified Capabilities

(ninguna)

## Impact

- **Código:** `apps/mobile/` (nuevo).
- **CI:** `.github/workflows/mobile-ci.yml` y `mobile-release.yml` (nuevos).
- **Herramientas:** `Makefile` (`mobile-test`).
- **Contratos:** se usa `telemetry-batch.v1` sin cambios; una prueba del serializador lo verifica.
- **Backend:** sin cambios.
