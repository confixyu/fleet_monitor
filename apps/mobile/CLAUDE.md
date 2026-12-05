# App móvil (Flutter): reglas específicas

## Herramientas
- `flutter analyze` con reglas estrictas, `dart format`, `flutter test`.
- Base de datos local: `drift` (SQLite). Gestión de estado: 🟡 por decidir en el bloque 7 (una sola, simple).

## Estructura
```
lib/
  domain/        # Dart puro: TelemetryPoint, SyncEngine, políticas de reintento (sin Flutter)
  data/          # drift (cola local), cliente HTTP, servicio de ubicación
  presentation/  # pantallas y estado de UI
```

## Reglas offline-first (no negociables)
- **Todo punto se escribe primero en SQLite, siempre**, haya red o no. Un solo camino de código.
- `event_id` = UUIDv7 generado en el dispositivo. Reenviar es seguro (el servidor deduplica).
- Estados del punto: `pending → in_flight → (borrado | pending | quarantined)`. Al iniciar la app, todo `in_flight` viejo vuelve a `pending`.
- Lotes de hasta 500 puntos, los más antiguos primero, con `Idempotency-Key` por lote.
- Errores `5xx`, timeout o sin red → backoff exponencial con jitter; respetar `Retry-After`. Errores `4xx` de validación → `quarantined` (no reintentar en bucle).
- `SyncEngine` recibe reloj, red y repositorio inyectados → se prueba sin dispositivo.
- La UI muestra los puntos pendientes y el último sync exitoso.
- Al recibir confirmación del servidor, los puntos se **borran** del SQLite (minimización de datos personales).

## Reglas de seguridad
- El token del dispositivo vive en almacenamiento seguro (Keychain / Keystore), nunca en SQLite, preferencias ni código.
- Flavor `prod`: solo HTTPS. Flavor `dev`: HTTP en claro permitido **solo** hacia el host de desarrollo (`network_security_config` en Android, excepción de ATS en iOS).
- `android:allowBackup="false"`. Permisos mínimos: ubicación precisa solo en primer plano.
- Sin logs de coordenadas en release. Build de release ofuscado (`--obfuscate --split-debug-info`).
- Fuera de alcance (Won't): ubicación en segundo plano. Captura solo con la app en primer plano.
