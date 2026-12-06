# Proposal

## Why

En el emulador, "Sincronizar ahora" con 0 pendientes no muestra ninguna reacción: no hay nada que enviar y "último sync" no cambia, así que el conductor cree que el botón no funciona. El usuario pidió que el botón siempre dé una respuesta visible.

## What Changes

- **Mientras sincroniza:** el botón muestra "Sincronizando…" y queda deshabilitado.
- **Al terminar una sincronización manual:** aparece un aviso breve (`SnackBar`):
  - "Nada pendiente": no había puntos;
  - "N puntos enviados": N aceptados por el servidor;
  - "Sin conexión, se reintentará": reintento pendiente;
  - "Dispositivo no autorizado": `401`/`403`.
- **El resumen del ciclo** sale del dominio: `SyncEngine.sync()` devuelve un `SyncReport` puro, con los aceptados, los rechazados y el resultado. La pantalla solo lo traduce a texto.
- **Las sincronizaciones automáticas** (temporizador, primer plano, umbral de 50) no muestran aviso, para no molestar al conductor.

**Dependencias nuevas:** ninguna.

## Capabilities

### New Capabilities

(ninguna)

### Modified Capabilities

- `offline-telemetry-sync`: respuesta visible de la sincronización manual.

## Impact

`apps/mobile/lib/domain` (`SyncEngine`, `SyncReport`), `apps/mobile/lib/presentation` (`SyncController`, `HomeScreen`) y sus pruebas. Sin cambios de backend.
