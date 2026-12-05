# Review

Una sola ronda de `/review`: se corrigen los hallazgos bloqueantes y mayores, y los menores quedan como deuda.

## Revisores

| Revisor | Modelo | Alcance |
|---|---|---|
| `architecture-guardian` | Opus | Capas, puertos, raíz de composición, cobertura de las specs y workflows |
| `streaming-resilience-reviewer` | Sonnet | `SyncEngine`, cola drift, gateway HTTP, disparadores y candado |
| `security-reviewer` | Sonnet | Token, red por flavor, manifiesto, logs, workflows, Fastlane y dependencias |

**Lo que confirmaron sin hallazgos:**
- **Arquitectura:** `lib/domain` en Dart puro; mapeo HTTP solo en `data`; Riverpod como única raíz de composición.
- **Cola:** `takeBatch` y `ack` transaccionales; orden por `recorded_at`; gzip, `Idempotency-Key`, timeout de 15 s y lote sin `vehicle_id`.
- **Seguridad del dispositivo:** M1 a M5.
- **CI/CD:** workflows con `contents: read`, SHAs fijados, `persist-credentials: false`, entradas validadas, keystore con `umask 077` y borrado con `if: always()`, y environment con aprobación.

## Hallazgos mayores (sin bloqueantes)

| # | Origen | Problema | Estado |
|---|---|---|---|
| MM1 | Resiliencia | Todo 4xx distinto de 401/429 manda el lote a cuarentena: un 403 o 404 sistémico vaciaría la cola hacia la cuarentena | Resuelto: `Rejected` solo con 400/413/415/422, 403 → no autorizado, otros 4xx → reintento; pausa tras 3 rechazos seguidos; `Retry-After` con tope de 5 min |
| MM2 | Resiliencia | Lotes atascados en `in_flight` si la app se reabre antes de 2 min o si falla SQLite a mitad de lote | Resuelto: al arrancar todo `in_flight` vuelve a `pending` (`recoverInFlight`); `try/finally` libera el lote ante cualquier error; spec y diseño ajustados |
| MM3 | Resiliencia y arquitectura | `on Object` se traga errores sin log; errores del ciclo escapan al temporizador | Resuelto: puerto `Logger` (solo contexto y tipo de error); el gateway solo captura E/S esperada; `sync()` nunca lanza |
| MM4 | Arquitectura | Un fallo del sync detiene la captura; el umbral de 50 pendientes vive en presentación sin prueba | Resuelto: grabación aislada del sync; umbral en `SyncEngine.onPointRecorded()` con prueba |
| MM5 | Arquitectura (AUD-011) | Las pruebas del candado y de "sin token no sincroniza" no pueden fallar | Resuelto: las dos pruebas fallan al quitar el candado o la condición (demostrado por mutación); texto en singular |

## Deuda (menores)

| # | Problema |
|---|---|
| DM1 | `PointQueue` tiene 9 métodos; conviene dividirlo en interfaces de rol (`PointSink`, `BatchOutbox`, `QueueMaintenance`, `PendingCounter`) con un solo adaptador |
| DM2 | El temporizador de 15 s y el disparo en primer plano viven en el widget; `RetryPolicy` crea su `Random` dentro del proveedor |
| DM3 | Cada reintento genera un `batch_id` nuevo: la deduplicación descansa solo en `event_id` (correcto, pero `Idempotency-Key` no aporta en reintentos) |
| DM4 | `resume()` no dispara un ciclo; la cuarentena de un punto no actualiza `updated_at`; `dropOlderThan` ignora los `in_flight` |
| DM5 | Sin keystore, el release se firma con la clave de debug; conviene fallar si `CI=true` |
| DM6 | Protección de tags `mobile-v*` y revisores del environment se configuran en GitHub, fuera del repositorio |
| DM7 | Símbolos de depuración como artefacto 90 días; `NSAllowsLocalNetworking` y la accesibilidad del Keychain a revisar antes de un release de iOS; SQLite sin cifrar (M6 es Should) |
| DM8 | La hora del último sync vive en memoria y se pierde al reiniciar la app |

**AUD-011:**
- **Visto fallar:** el informe de implementación declara por tarea qué pruebas se vieron fallar por aserción.
- **Por reversión de la línea clave:** 3.3 (`SecureTokenStore`, `PointRecorder`).
- **Sin prueba:** `GeolocatorLocationSource`, porque necesita el plugin nativo.
- **Por herramienta:** 5.2 y 5.3 se verificaron con `fastlane lanes` y `actionlint`.

## Veredicto

**Sin hallazgos bloqueantes ni mayores abiertos.** Queda la deuda DM1–DM8.

**Verificación tras las correcciones:** `make mobile-test` (72 pruebas), `flutter build apk --flavor dev --debug` y `openspec validate mobile-app --strict`, en verde.

**Verificación en el emulador (6.2):** sin pérdidas ni duplicados; encontró y corrigió dos defectos (consentimiento de Google que detenía la captura y falta de una forma de cambiar el token), detallados en `verification.md` y registrados en AUD-014.
