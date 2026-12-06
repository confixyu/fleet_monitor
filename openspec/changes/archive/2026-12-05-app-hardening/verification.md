# Verification

Verificación del 2026-12-05 con el sistema levantado, el emulador Android `Medium_Phone_API_37.0` y Chrome.

## Comprobaciones automáticas (tarea 3.1)

| Comprobación | Resultado |
|---|---|
| `make mobile-test` | `dart format` y `flutter analyze` sin avisos; 92 pruebas |
| `make dashboard-test` | ESLint y `tsc` limpios; 79 pruebas |
| `flutter build apk --flavor dev --debug` | Compila |
| `CI=true ./gradlew assembleDevRelease` sin keystore | Falla con "Release builds in CI need ANDROID_KEYSTORE_PATH …: refusing to sign with the debug key" |
| `openspec validate app-hardening --strict` | Válido |

## Comprobaciones reales (tarea 3.2, AUD-014)

| Escenario | Resultado |
|---|---|
| Último sync tras reiniciar | Tras sincronizar, el emulador se reinició en frío. Al abrir la app ya mostraba "último sync 19:49", antes de cualquier envío nuevo, con "1 pendiente" en singular. Esto también ejercitó la migración del esquema 1 al 2 sobre una base real con datos |
| Arranque con la corrección AH1 | La app recupera, sincroniza y muestra "0 pendientes · último sync 20:06" |
| Sesión vencida en el dashboard | Con el dashboard abierto, se borró la cookie con `POST /v1/auth/logout` desde la página y se reinició `fleet-api`. Al reconectar, el dashboard mostró el login sin el mapa y sin errores en la consola |

## Limitaciones

- El primer intento de la verificación en el emulador se bloqueó por una actualización del sistema de Android ("Updating…"); se reinició el emulador en frío, sin borrar datos.
- Un error transitorio del flujo en vivo con la sesión ya vencida solo se detecta cuando el navegador cierra la fuente (`CLOSED`).
