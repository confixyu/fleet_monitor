# Review

Una sola ronda de `/review`: se corrigen los hallazgos bloqueantes y mayores; los menores, cuando son baratos y el usuario lo aprueba.

## Revisores

| Revisor | Modelo | Resultado |
|---|---|---|
| `architecture-guardian` | Sonnet | Sin bloqueantes ni mayores |
| `streaming-resilience-reviewer` | Sonnet | 2 mayores |

**Lo que confirmaron sin hallazgos:**
- **Puertos:** de rol, con 3 métodos o menos, y cada consumidor recibe solo el suyo; `lib/domain` en Dart puro; Riverpod como única raíz de composición.
- **Migración:** del esquema 1 al 2, aditiva y sin tocar `pending_points`.
- **`last_success_at`:** sus errores no cortan el ciclo.
- **Gradle:** la comprobación del keystore cubre toda tarea de release y no afecta a los builds de depuración.
- **Dashboard:** `onSessionLost` y `checkSession` inyectados y `parse` seguro.

## Hallazgos mayores (sin bloqueantes)

| # | Problema | Estado |
|---|---|---|
| AH1 | El temporizador y la captura arrancaban antes de `recover()`: un lote tomado durante la recuperación volvía a `pending` y se reenviaba (duplicado en el envío, sin pérdida) | Resuelto: `start()` espera `recover()` antes del temporizador y del primer sync, y la captura arranca después. La prueba falló antes (`Expected: <0>, Actual: <2>`) |
| AH2 | Sin pruebas de un `202` vacío ni de un `202` parcial | Resuelto: dos pruebas, demostradas revirtiendo `_backOff` y `release` |

**Menores corregidos (aprobado):**
- **Timeout:** 5 s en la comprobación de sesión del flujo en vivo; al vencer, reconecta sin cerrar la sesión.
- **Prueba de 5xx:** un 5xx al comprobar la sesión no la cierra.
- **Documentación:** `design.md` sitúa la comprobación del keystore en `taskGraph.whenReady`.

## Deuda (menores)

| # | Problema |
|---|---|
| D1 | `SyncEngine` recibe 9 dependencias por constructor (legítimo por los roles; vigilar si crece) |
| D2 | Un `202` con solo rechazados cuenta como último sync correcto |
| D3 | La captura espera al primer sync al arrancar: con red lenta tarda un poco más en empezar |
| D4 | Un error transitorio del flujo con la sesión ya vencida solo se detecta al quedar `CLOSED` |

## Veredicto

**Sin hallazgos bloqueantes ni mayores abiertos.** Queda la deuda D1–D4.
