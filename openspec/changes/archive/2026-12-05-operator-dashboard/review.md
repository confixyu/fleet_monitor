# Review

Una sola ronda de `/review`, según el proceso acordado para los changes restantes: se corrigen los hallazgos bloqueantes y mayores, y los menores quedan como deuda.

## Revisores

| Revisor | Modelo | Alcance |
|---|---|---|
| `architecture-guardian` | Opus | Capas, DI, puertos, cobertura de las specs y dashboard |
| `security-reviewer` | Sonnet | Login, sesión, SSE, migración `0005`, dashboard, nginx, Compose y dependencias npm |
| `streaming-resilience-reviewer` | Sonnet | Consumidor del *feed*, `LiveFleetFeed`, SSE, cierre, repositorios y cliente en tiempo real |

**Lo que los tres confirmaron sin hallazgos:**
- **Arquitectura:** los 5 contratos de `import-linter`; las dependencias se crean solo en `bootstrap`; un caso de uso por archivo.
- **Sesión:** EdDSA con `aud`, `iss` y `exp` obligatorios; Argon2id con respuesta uniforme; cookie `HttpOnly`, `Secure` y `SameSite=Strict`; sin CORS y con `Origin` exacto.
- **Base de datos:** SQL parametrizado con timeouts; migración `0005` con permisos mínimos de solo lectura.
- **Dashboard:** F1, F2 y F4 con sus pruebas.
- **Contenedores:** nginx no root, de solo lectura y con `X-Forwarded-For` sobrescrito.

## Hallazgos mayores (sin bloqueantes)

| # | Origen | Problema | Estado |
|---|---|---|---|
| M1 | Seguridad (B1) | El SSE solo valida la sesión al conectar: una conexión abierta sigue recibiendo la flota después del `exp` | Resuelto: `VerifiedSession` lleva el `exp`; el flujo termina al vencer, con el `Clock` inyectado (prueba de abuso) |
| M2 | Resiliencia y arquitectura | Un `vehicles.updated` más viejo que el *snapshot* hace retroceder al vehículo en el mapa; `alerts` crece sin límite | Resuelto: el *store* solo aplica un vehículo con `last_seen_at` igual o más reciente; alertas acotadas a 200 |
| M3 | Resiliencia | Con el consumidor de Kafka muerto, los latidos siguen y el dashboard muestra "conectado" con datos congelados | Resuelto: con el consumidor muerto los flujos abiertos terminan y los nuevos reciben 503 `problem+json` |
| M4 | Resiliencia | Si falla el *snapshot*, la suscripción no se libera y crece con cada reintento | Resuelto: *snapshot* dentro del `try` y `finally: unsubscribe` idempotente (fallo y cancelación probados) |
| M5 | Arquitectura | `LiveFleetFeed` usa `asyncio` en `application` y dos relojes para la misma espera | Resuelto: `application` sin `asyncio` (callback `on_ready`, prueba por `ast`); el despertador vive en `sse.py`; un solo reloj |
| M6 | Arquitectura (DI2) | Dependencias HTTP y del consumidor tipadas con clases concretas en vez de puertos | Resuelto: puertos `FeedSink`, `FeedSubscriptions`, `FeedSubscription`, `SessionVerifier` y `LoginLimiter`; consumidor probado con un *sink* propio |

## Deuda (menores)

| # | Problema |
|---|---|
| D1 | `fleet-api` comparte la red `edge` con `ingestion` y `k6`: un servicio comprometido podría forjar `X-Forwarded-For` y saltar el límite de login |
| D2 | Con el puerto publicado, el NAT de Docker hace que todos los clientes compartan el cupo de 5 logins por minuto (aceptable en local) |
| D3 | Un `401` en el SSE por sesión vencida reintenta cada 30 s en vez de volver al login; `JSON.parse` sin `try/catch` en los *listeners* |
| D4 | Un cliente lento pierde alertas antiguas de su cola sin registro (las recupera al reconectar) |
| D5 | Un error inesperado de un mensaje (no de contrato) detiene el consumidor; tras una reasignación, `latest` descarta el hueco |
| D6 | `SessionTokenIssuer` vive en `fleet.shared` aunque solo lo usa `fleet-api` |
| D7 | Sin CSP (F3 es Should); imágenes fijadas por tag y no por digest; Safari descarta la cookie `Secure` en `http://localhost` |
| D8 | Estado inicial del *hook* `reconnecting` en vez de `connecting`; primitivos en los *value objects* de lectura (admitido en un contexto de lectura) |

**AUD-011:** los informes de implementación declaran, por tarea, qué pruebas se vieron fallar por aserción y cuáles se demostraron revirtiendo la línea clave. Ejemplos:
- **Por aserción:** 45 pruebas de la API (`404 == 401`) y 12 del *feed*.
- **Revirtiendo la línea clave:** el orden de suscripción y *snapshot* y la prueba de logs D5.
- **Excepción:** `client.test.ts` del dashboard pasó en su primera ejecución, porque se escribió después del cliente.

## Veredicto

**Sin hallazgos bloqueantes ni mayores abiertos.** Queda la deuda D1–D8, más:
- **D9:** `FleetApiDependencies` tiene 8 campos (contenedor de transporte, sin agrupación natural).
- **D10:** `mypy` sobre `tests/` da 37 errores previos en otros módulos; `make typecheck` solo cubre `src`.

**Verificación tras las correcciones:** `make check` (624 pruebas, 5 contratos, `spec-check` sin avisos), `make test-integration` (138) y `make dashboard-test` (33), en verde.

**Pendiente:** la verificación con el sistema levantado (tareas 5.1, 6.1 y 6.2), que necesita `.env`.
