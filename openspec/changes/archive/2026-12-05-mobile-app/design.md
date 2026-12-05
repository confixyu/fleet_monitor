# Design

## Context

La motivación está en `proposal.md` y el comportamiento en `specs/`. El diseño de fondo ya existe en `docs/07-mobile/offline-first.md` (cola, máquina de estados y protocolo) y `docs/07-mobile/mobile-cicd.md`; este documento fija lo que se implementa y lo que se recorta.

**Estado actual:**
- La ingesta acepta `POST /v1/telemetry/batches` con el token del dispositivo (`aud=fleet-ingestion`), gzip opcional e `Idempotency-Key`, y responde `202` con `accepted` y `rejected`.
- `make device-token DEVICE=<id> VEHICLE=<id>` emite el token de un dispositivo semilla.
- `apps/mobile/` solo tiene `CLAUDE.md`. Flutter 3.47.9 y Dart 3.13.7 están instalados.
- El objetivo `mobile-test` del `Makefile` aún no ejecuta nada útil.

**Criterio:** alcance recortado a lo que pide la prueba: offline-first sólido y archivos de CI/CD, sin iOS release ni extras.

## Goals / Non-Goals

**Goals:**
- Un `SyncEngine` probado sin dispositivo que garantice cero pérdidas y cero duplicados ante red caída, errores del servidor y cierres de la app.
- Archivos de CI/CD completos y coherentes con `mobile-test`.

**Non-Goals:**
- Ubicación en segundo plano, SQLCipher, muestreo adaptativo, iOS release, `connectivity_plus`.

## Decisions

### 1. Capas
| Capa | Contenido |
|---|---|
| `lib/domain` (Dart puro, sin Flutter ni paquetes de I/O) | `TelemetryPoint`, `QueuedPoint`, `BatchOutcome` (resultado del envío como tipo sellado: `Accepted`, `Rejected`, `Unauthorized`, `RetryLater(retryAfter?)`), `RetryPolicy` y `SyncEngine`. Puertos: `PointQueue`, `IngestionGateway`, `Clock`, `IdGenerator`, `Random` (para el jitter) |
| `lib/data` | `DriftPointQueue` (drift), `HttpIngestionGateway` (http, gzip con `dart:io`, timeout de 15 s; traduce códigos HTTP a `BatchOutcome`), `GeolocatorLocationSource`, `SecureTokenStore` y el serializador del lote |
| `lib/presentation` | Riverpod: proveedores que conectan las piezas (la raíz de composición), pantalla de token y pantalla principal |

- **Por qué un tipo sellado:** el `SyncEngine` decide qué hacer con cada resultado sin conocer HTTP; el mapeo de códigos vive solo en `data` y se prueba aparte.
- **Ciclo de vida:** el `SyncEngine` se dispara con un temporizador de 15 s, al volver a primer plano y tras capturar si hay ≥ 50 pendientes. Un candado en memoria impide ciclos concurrentes. Durante un backoff, los disparadores no envían hasta que vence la espera.

### 2. Cola
- Tabla `pending_points` de `offline-first.md` §3, con índice `(status, recorded_at)`.
- `takeBatch(limit, batchId, now)` marca `in_flight` en una transacción; `ack(accepted, rejected)` borra y pone en cuarentena en una transacción; `release(batchId)` devuelve a `pending`; `recoverInFlight()` al iniciar (devuelve todo `in_flight` a `pending`: sin envío vivo tras un reinicio); `dropOlderThan(cutoff)` para la ventana de 24 h.
- **Cálculo (AUD-001):** 24 h a 1 punto cada 5 s son 17.280 puntos, unos 2 MB en SQLite; vaciarlos son 35 lotes de 500, menos de un minuto con la latencia local.
- La cuarentena se purga a los 7 días.

### 3. Seguridad y plataforma
- **Token:** `flutter_secure_storage`. La pantalla de configuración lo recibe pegado; la app nunca lo muestra completo ni lo registra.
- **Android:** `productFlavors` `dev` y `prod`. `src/dev/res/xml/network_security_config.xml` permite tráfico en claro solo hacia `10.0.2.2` (el host desde el emulador); `prod` lo prohíbe. `allowBackup="false"`. Permisos `ACCESS_FINE_LOCATION` y `ACCESS_COARSE_LOCATION`, sin `ACCESS_BACKGROUND_LOCATION`. URL de ingesta por flavor con `--dart-define=INGESTION_URL` (no es un secreto).
- **iOS:** configuración por defecto (ATS solo HTTPS) más `NSAllowsLocalNetworking` para el simulador y `NSLocationWhenInUseUsageDescription`.
- **Logs:** la app no registra coordenadas ni el token; en release, `debugPrint` no se usa para datos.

### 4. CI/CD
- **`mobile-ci.yml`:** `subosito/flutter-action` con la versión de `apps/mobile/.flutter-version`, `make mobile-test` y `flutter build apk --flavor dev --debug`. Una prueba de Dart verifica el serializador contra `contracts/telemetry-batch.v1.schema.json` leyendo sus campos obligatorios y permitidos, sin paquete de JSON Schema.
- **`mobile-release.yml`:** un job Android con el environment `mobile-release`; Ruby con `ruby/setup-ruby` y `bundler-cache`; keystore decodificado en `$RUNNER_TEMP` y borrado en un paso `if: always()`.
- **Fastlane:** `Gemfile` con `fastlane` 2.242.0 fijado y `Gemfile.lock` resuelto con `bundle lock`. Gems instaladas solo en `apps/mobile/vendor/bundle` (ignorado por git) para comprobar `fastlane lanes` en local.
- **Firma:** `android/app/build.gradle(.kts)` lee el keystore desde variables de entorno solo si existen; sin ellas, el release local usa la firma de depuración.

## Risks / Trade-offs

- **[Compromiso] Sin `connectivity_plus`, la reconexión se detecta en el siguiente tic de 15 s.** → Aceptado: el requisito es no perder puntos, no la inmediatez.
- **[Riesgo] Las pruebas de drift necesitan SQLite nativo en la máquina.** → Se usan bases en memoria de drift en las pruebas de la cola; macOS y Ubuntu traen `libsqlite3`.
- **[Compromiso] Sin release de iOS.** → Documentado como Could; los archivos de Android cubren la automatización que pide la prueba.
- **[Riesgo] El aviso de la cadena de Android en `flutter doctor`.** → Se verifica en la tarea de build; si faltan licencias se aceptan con `flutter doctor --android-licenses`, con aprobación.

## Migration Plan

App nueva: no hay migración. La versión 1 del esquema de drift es la inicial.
