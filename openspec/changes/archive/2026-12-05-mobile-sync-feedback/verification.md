# Verification

Verificación del 2026-12-05 con el emulador Android `Medium_Phone_API_37.0` y el sistema levantado.

| Comprobación | Resultado |
|---|---|
| `make mobile-test` | `dart format` y `flutter analyze` sin avisos; 113 pruebas |
| `flutter build apk --flavor dev --debug` | Compila |
| `openspec validate mobile-sync-feedback --strict` | Válido |
| Emulador, 0 pendientes, "Sincronizar ahora" | Aviso "Nada pendiente" |
| Emulador, tras mover la posición, "Sincronizar ahora" | Aviso "1 punto enviado" y "último sync 20:40" |

Las sincronizaciones automáticas (al arrancar, cada 15 s, al volver a primer plano y por umbral) no muestran avisos: lo cubren dos pruebas de widget, una demostrada revirtiendo la línea clave.
