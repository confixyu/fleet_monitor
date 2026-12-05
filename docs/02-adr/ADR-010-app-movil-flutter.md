# ADR-010: App del conductor en Flutter con cola SQLite (drift)

- **Estado:** Aceptado
- **Fecha:** 2026-12-05
- **Relacionado con:** ADR-011 (ingesta por lotes), ADR-017 (seguridad), [offline-first.md](../07-mobile/offline-first.md)

## Contexto

Los requisitos piden una app móvil (React Native u otra) que envíe coordenadas, persista localmente sin red y sincronice en bloque al reconectar, con CI/CD automatizado.

## Decisión

| Pieza | Elección | Motivo |
|---|---|---|
| Framework | Flutter | Elección del equipo; una base de código para Android e iOS |
| Persistencia local | `drift` sobre SQLite | Tipado, migraciones, transacciones; cumple literalmente "SQLite" del enunciado |
| Ubicación | Plugin de geolocalización en **primer plano** | La ubicación en segundo plano es Won't (permisos, revisión de tiendas, posibles licencias de plugins) |
| Secretos | Almacenamiento seguro (Keychain / Keystore) | Token del dispositivo (ADR-017) |
| Identificadores | UUIDv7 generado en el dispositivo | Idempotencia de punta a punta y orden temporal |
| Estado de UI | Riverpod | Una sola solución, con inyección de dependencias que facilita las pruebas |
| Red | Cliente HTTP con timeout explícito y gzip | Lotes de hasta 500 puntos |
| Arquitectura | `domain` (Dart puro: `SyncEngine`) / `data` / `presentation` | El motor de sync se prueba sin dispositivo |
| Flavors | `dev` (HTTP permitido solo hacia el host de desarrollo) y `prod` (solo HTTPS) | Seguridad sin fricción en desarrollo |
| CI/CD | GitHub Actions + Fastlane | [mobile-cicd.md](../07-mobile/mobile-cicd.md) |

Las dependencias concretas (nombres y versiones) se aprueban al implementar, según la regla de `CLAUDE.md`.

## Consecuencias

- ✅ La lógica crítica (cola, reintentos, idempotencia) es Dart puro y se prueba con reloj y red falsos.
- ⚠️ Sin segundo plano, la captura se detiene si la app se cierra. Documentado como evolución (servicio en primer plano en Android, permiso "Siempre" en iOS).
