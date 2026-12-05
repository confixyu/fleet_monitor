# Verification

Verificación del 2026-12-05 con el sistema levantado (`make up`) y el emulador Android `Medium_Phone_API_37.0`.

## Comprobaciones automáticas (tarea 6.1)

| Comprobación | Resultado |
|---|---|
| `make mobile-test` | `dart format` y `flutter analyze` sin avisos; 73 pruebas |
| `flutter build apk --flavor dev --debug` | Compila; el manifiesto combinado tiene `allowBackup="false"`, `networkSecurityConfig` y no pide ubicación en segundo plano |
| `bundle exec fastlane lanes` | Lista `android beta` y `android artifact` |
| `actionlint` sobre `mobile-ci.yml` y `mobile-release.yml` | Sin avisos |
| `openspec validate mobile-app --strict` | Válido |
| `lib/domain` | Dart puro (sin Flutter, drift, http, geolocator ni `dart:io`) |

## Escenario manual en el emulador (tarea 6.2)

Dispositivo semilla `SIM-0500`, token generado con `make device-token` y escrito con `adb` sin mostrarlo. Posiciones simuladas con `adb emu geo fix`.

| Paso | Resultado |
|---|---|
| App sin token | Muestra "Configurar dispositivo" y no sincroniza |
| Red cortada (`svc wifi/data disable`) y 12 posiciones | "Captura activa", **12 pendientes**; 0 puntos en el servidor |
| Cierre y reapertura de la app sin red | La cola conserva los 12 puntos |
| Red restablecida con un token mal escrito | `401`: la app muestra "Dispositivo no autorizado", pausa la sincronización y **conserva los 12 puntos** |
| "Cambiar token" y token correcto | La sincronización se reanuda: un lote `202` |
| Base de datos | 13 puntos del vehículo (12 sin red y 1 posterior), **13 `event_id` distintos**: sin pérdidas ni duplicados; `vehicle_state` con la última posición |
| Pantalla tras sincronizar | **0 pendientes** |

## Defectos encontrados y corregidos durante la verificación

- **La captura se detenía si el conductor rechazaba "Location Accuracy".** `AndroidSettings` usaba por defecto el proveedor *fused* de Google Play, que en cada arranque del *stream* pide ese consentimiento (envía datos de sensores y redes a Google) y termina el *stream* con error si se rechaza. Corrección: `forceLocationManager: true` en `geolocator_location_source.dart`, que usa el `LocationManager` de Android, sin depender de Google Play ni de ese consentimiento.
- **No había forma de cambiar un token inválido.** El aviso decía "Revisa el token", pero ninguna pantalla llamaba a `TokenController.clear()`; la única salida era borrar los datos de la app y, con ellos, la cola. Corrección: botón "Cambiar token" en el aviso, que borra solo el token; la prueba de widget `an unauthorized device can change its token and keeps its points` falló antes de añadirlo (no encontraba el botón).
- Las pruebas automáticas no detectaron ninguno de los dos: `GeolocatorLocationSource` no tiene prueba (requiere el plugin nativo) y la prueba de "no autorizado" no comprobaba cómo salir de ese estado.
- El token mal escrito lo causó `adb shell input text` con 352 caracteres de una vez; escrito en fragmentos de 40 llegó completo. No es un defecto de la app.

## Limitaciones

- La hora del último sync correcto vive en memoria: tras reiniciar la app se muestra "sin sincronizar aún" hasta el siguiente envío (deuda DM8).
- El AAB de release (`fastlane android artifact`) no se generó en esta máquina: falla al quitar los símbolos de depuración de las librerías nativas porque falta `cmdline-tools` del SDK de Android. Los runners de GitHub traen el SDK completo.
