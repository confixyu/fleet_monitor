# Design

## Context

`SyncEngine.sync()` hoy no devuelve nada, y `HomeScreen` llama a `syncNow()` sin esperar su resultado.

## Goals / Non-Goals

**Goals:** una respuesta visible en cada sincronización manual.

**Non-Goals:** cambiar el protocolo de envío o los avisos de las sincronizaciones automáticas.

## Decisions

1. **`SyncReport` en `domain`**, una clase pura con `accepted`, `rejected` y `outcome` (`nothingPending`, `sent`, `rejected`, `retryLater`, `unauthorized`) y `retryPending`:
   - `sync()` suma los aceptados y rechazados de todos los lotes del ciclo;
   - si ya hay un ciclo en curso, devuelve el mismo `Future`, así que dos pulsaciones ven el mismo informe;
   - los puntos ya enviados cuentan aunque el ciclo se detenga después (`sent` con `retryPending`), y un ciclo solo con rechazos es `rejected`.
2. **`SyncController.syncNow()`** devuelve `Future<SyncReport>` y expone `syncing: bool` en su estado.
3. **`HomeScreen`** muestra el botón según `syncing` y, al completarse la llamada manual, muestra un `SnackBar` con un texto puro (`syncReportText(report)`), que se prueba aparte.

## Risks / Trade-offs

- **[Compromiso] Un `retryLater` por backoff vigente también muestra "Sin conexión, se reintentará".** → Aceptable: el efecto para el conductor es el mismo.

## Migration Plan

Sin migraciones.
