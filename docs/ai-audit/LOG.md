# Registro de auditoría del código y las decisiones generadas por IA

> Hallazgos en el código y las decisiones propuestas por la IA, y cómo se corrigieron.
> Cada entrada termina en una **regla** que se añade a `CLAUDE.md`, para que el error no se repita.
> Se registra con `/audit-entry`.

## Formato

```markdown
## AUD-XXX: <título>
- **Fecha / bloque:**
- **Qué generó la IA:**
- **Problema y escenario de falla:**
- **Cómo se detectó:** subagente / prueba / hook / CI / revisión manual
- **Refactor aplicado:** (archivos)
- **Regla añadida a CLAUDE.md:**
- **¿Automatizada?:** (lint, import-linter, prueba, hook) o "no, revisión manual"
```

---

## AUD-009: Reglas de OpenSpec descartadas en silencio por YAML sin comillas

- **Fecha / bloque:** 2026-12-05 / Adopción de OpenSpec
- **Qué generó la IA:** una regla de `rules.tasks` en `openspec/config.yaml` con dos puntos seguidos de espacio sin comillas (`la casilla "- [ ] Revisión: /review …"`).
- **Problema y escenario de falla:** YAML leyó la regla como un par clave/valor y OpenSpec descartó todas las reglas de `tasks` (menos de 300 líneas, prueba primero, pruebas de abuso). Solo lo avisaba `openspec doctor`; `make spec-check` (`openspec validate`) seguía en verde, así que el siguiente change se habría planeado sin esas reglas.
- **Cómo se detectó:** el subagente `architecture-guardian` durante `/review`, confirmado con `openspec doctor`.
- **Refactor aplicado:** regla reescrita sin dos puntos seguidos de espacio (`openspec/config.yaml`); `make spec-check` ejecuta también `openspec doctor` y falla si hay avisos (`Makefile`); la evidencia de revisión pasó de una casilla de `tasks.md` a `openspec/changes/<nombre>/review.md` (`.claude/commands/review.md`, `confirm-review`).
- **Regla añadida a CLAUDE.md:** "(AUD-009) Tras configurar una herramienta, comprobar que la carga como se espera (por ejemplo, con `openspec doctor`), no solo que la sintaxis sea válida."
- **¿Automatizada?:** sí, `make spec-check` falla si `openspec doctor` avisa.

---

## AUD-008: Reglas obligatorias configuradas como guía opcional de OpenSpec

- **Fecha / bloque:** 2026-12-05 / Adopción de OpenSpec
- **Qué generó la IA:** al configurar `openspec/config.yaml`, puso prohibiciones (no añadir dependencias, no editar `.env`, migraciones ni lockfiles, no dar por terminado con fallos) en `operations.*.guidance`, sin comprobar cómo usa la herramienta ese campo.
- **Problema y escenario de falla:** las *skills* de OpenSpec tratan la `guidance` como sugerencia ("operation guidance remains advisory"). Durante `/openspec-apply-change`, la IA podría descartar una regla que choca con otra instrucción y, por ejemplo, añadir una dependencia sin aprobación. Además, el config omitía las reglas de DDD, riesgos y escenarios de abuso que pedía `/plan-feature`.
- **Cómo se detectó:** el subagente `architecture-guardian` durante `/review`, antes del commit. Verificado en `.agents/skills/openspec-archive-change/SKILL.md:236`.
- **Refactor aplicado:** `openspec/config.yaml`: las prohibiciones quedaron solo en `CLAUDE.md` (la guía remite a él); las verificaciones obligatorias pasaron a acciones de `lifecycle` que el agente sigue sin preguntar (`verify-change` al terminar *apply*, `confirm-review` antes de archivar, que comprueba el registro de revisión `openspec/changes/<nombre>/review.md`); el control que de verdad se ejecuta es `make check`, que incluye `make spec-check`; se completaron las reglas de `proposal`, `specs`, `design` y `tasks`. Sintaxis verificada en los tipos del paquete instalado (`dist/core/lifecycle.d.ts`).
- **Regla añadida a CLAUDE.md:** "(AUD-008) Antes de configurar una herramienta, verificar en su documentación o en su código qué campos son obligatorios y cuáles son sugerencias. Las reglas obligatorias viven en `CLAUDE.md` o en controles que se ejecutan, nunca solo en campos de guía."
- **¿Automatizada?:** en parte. `make spec-check` valida specs y changes y, desde AUD-009, falla si `openspec doctor` detecta configuración que OpenSpec ignora; que una regla obligatoria no quede como sugerencia se revisa a mano.

---

## AUD-007: Detección de "sin señal" con la hora del evento

- **Fecha / bloque:** 2026-12-05 / Diseño (flujo F3 del sweeper)
- **Qué generó la IA:** el sweeper marcaba `offline` a los vehículos con `last_seen_at` (hora del dispositivo) antigua.
- **Problema y escenario de falla:** el reloj del teléfono puede estar desfasado. Un dispositivo con el reloj 10 minutos atrasado sería marcado `offline` mientras envía datos sin parar; uno adelantado nunca lo sería.
- **Cómo se detectó:** revisión de consistencia entre `flows.md` y `stream-processing.md` (el documento del procesador distinguía ambas horas).
- **Refactor aplicado:** la vivacidad usa `last_received_at` (hora del servidor); las reglas de negocio (detenciones, alertas) usan la hora del evento. Tipos distintos `EventTime` / `ReceivedTime` en el dominio para que mezclarlos sea un error de tipos.
- **Regla añadida a CLAUDE.md:** cubierta por "distinguir `recorded_at` (evento) de `received_at` (recepción)" + invariante I6.
- **¿Automatizada?:** sí, `mypy --strict` con los value objects distintos.

---

## AUD-006: Protección contra suplantación de vehículo por verificación en tiempo de ejecución, en vez de por diseño

- **Fecha / bloque:** 2026-12-05 / Diseño de seguridad (ADR-017, primera versión)
- **Qué generó la IA:** "si el cuerpo trae un `vehicle_id` distinto al del token → `403`".
- **Problema y escenario de falla:** mantiene en el contrato un campo controlado por el atacante y depende de que **cada** camino de código recuerde comparar. Un endpoint nuevo o un refactor que olvide la comparación reabre OWASP API1 (BOLA).
- **Cómo se detectó:** revisión del contrato del lote al congelar `contracts/` (¿por qué el dispositivo envía un dato que el servidor ya conoce?).
- **Refactor aplicado:** el contrato `telemetry-batch.v1` **no tiene** `vehicle_id` y tiene `additionalProperties: false`: la suplantación es imposible por construcción. Verificado con el ejemplo `invalid-telemetry-batch.v1.with-vehicle-id.json` (rechazado por el esquema).
- **Regla añadida a CLAUDE.md:** "El `vehicle_id` sale del token, nunca del cuerpo (el contrato no lo incluye; campos extra → `422`)."
- **¿Automatizada?:** sí, prueba de contrato y caso de abuso 1 de SECURITY.md.

---

## AUD-005: Un solo par de claves para firmar tokens de dispositivos y sesiones de operadores

- **Fecha / bloque:** 2026-12-05 / Diseño de seguridad (`make keys`, entorno local)
- **Qué generó la IA:** un único par Ed25519 (`jwt_private.pem` / `jwt_public.pem`) para todo.
- **Problema y escenario de falla:** `fleet-api` necesita la clave privada para emitir sesiones de operador. Con un solo par, comprometer `fleet-api` permitiría **emitir tokens de dispositivo** y escribir telemetría falsa por cualquier vehículo. Viola el principio de mínimo privilegio y la separación de propósitos de las claves.
- **Cómo se detectó:** revisión de la tabla de secretos por contenedor (`local-environment.md`): un servicio de lectura recibía una clave capaz de firmar escrituras.
- **Refactor aplicado:** dos pares (`device_signing_*`, `session_signing_*`); la privada de dispositivos solo en el script de aprovisionamiento, la de sesiones solo en `fleet-api`; `aud` distinto por tipo de token.
- **Regla añadida a CLAUDE.md:** "Dos pares de claves… Los demás servicios solo tienen claves públicas."
- **¿Automatizada?:** parcial: el hook bloquea crear o editar claves a mano; `security-reviewer` revisa la distribución de secretos.

---

## AUD-004: Tiempo real con reenvío 1:1 de eventos al navegador

- **Fecha / bloque:** 2026-12-05 / Diseño (plan inicial, sección 3.3: "el gateway consume eventos y los reparte por SSE"; `docs/PLAN.md` se eliminó al adoptar OpenSpec y sigue en el historial de git, commit `51c446b`)
- **Qué generó la IA:** reenviar cada `vehicle.state-changed` a cada navegador conectado, y autenticar el SSE "con JWT" sin precisar cómo.
- **Problema y escenario de falla:** con la escala de diseño (1.000 actualizaciones/s), cada navegador recibiría 1.000 mensajes por segundo: la UI se congela y el ancho de banda crece con operadores × vehículos. Además, `EventSource` no permite cabeceras de autenticación, lo que empuja a poner el token en la URL (queda en logs, historial y proxies).
- **Cómo se detectó:** al contrastar el diseño del ADR-006 con el cálculo de capacidad de `requirements.md §4`.
- **Refactor aplicado:** agregación por segundo en `fleet-api` (último estado por vehículo → un evento `vehicles.updated` por segundo), snapshot al conectar, alertas sin agregación; sesión en cookie `HttpOnly` + `SameSite=Strict`, nunca el token en la URL.
- **Regla añadida a CLAUDE.md:** "Nunca tokens en la URL…"; y como criterio de revisión: todo flujo hacia clientes se dimensiona con el cálculo de capacidad.
- **¿Automatizada?:** parcial: prueba de que `vehicles.updated` se emite como máximo una vez por segundo con N eventos de entrada.

---

## AUD-003: Ingesta autenticada con una API key estática compartida

- **Fecha / bloque:** 2026-12-05 / Entorno agéntico (`.env.example` inicial)
- **Qué generó la IA:** `INGESTION_API_KEY=dev-only-change-me`, "API key estática; JWT es Could", con el `vehicle_id` enviado en el cuerpo del lote.
- **Problema y escenario de falla:** un solo secreto para miles de dispositivos. Un teléfono robado o una app descompilada compromete **toda la flota**: cualquiera puede escribir posiciones de cualquier vehículo, no hay forma de saber qué dispositivo envió un punto (repudio) ni de revocar uno sin cambiar la clave a todos. Viola OWASP API2 (autenticación rota) y API1 (BOLA).
- **Cómo se detectó:** al exigir explícitamente "seguridad, encriptación, protocolos y buenas prácticas", se hizo un modelo de amenazas STRIDE y la clave compartida falló en suplantación, repudio y elevación de privilegios.
- **Refactor aplicado:** JWT por dispositivo firmado con Ed25519 (`sub=device_id`, `vid=vehicle_id`, `aud`, `iss`, `exp`), allowlist de algoritmos (RFC 8725), verificación sin estado en la ingesta, revocación por dispositivo, token en Keychain/Keystore en el móvil (ADR-017).
- **Regla añadida a CLAUDE.md:** sección "Reglas de seguridad".
- **¿Automatizada?:** sí: casos de abuso 1–2 de SECURITY.md, errores de seguridad en el 5 % de k6, `security-reviewer`.

---

## AUD-002: Zonas de disponibilidad consultadas dinámicamente en Terraform

- **Fecha / bloque:** 2026-12-05 / IaC, generación inicial
- **Qué generó la IA:** `data "aws_availability_zones"` + `slice(..., 0, 2)` para elegir las zonas de la VPC, las subredes y los brokers de MSK.
- **Problema y escenario de falla:** el resultado de la consulta depende de lo que AWS devuelva en cada `plan`. Si AWS agrega o reordena zonas, las dos primeras pueden cambiar y Terraform propondría recrear subredes, la base de datos y el clúster de MSK: pérdida de servicio y, potencialmente, de datos.
- **Cómo se detectó:** `checkov` (CKV_AWS_394) en la primera pasada: 221 aprobados, 1 fallo.
- **Refactor aplicado:** variable `availability_zones` con zonas fijas y validación de mínimo 2 (`variables.tf`, `locals.tf`, `network.tf`). Resultado: 223 aprobados, 0 fallos.
- **Regla añadida a CLAUDE.md:** "No depender de consultas dinámicas que cambian la infraestructura solas: fijarlas en variables."
- **¿Automatizada?:** sí, `checkov` en `infra-ci.yml` y en `make iac-check`.

---

## AUD-001: Intervalo de chunk de TimescaleDB elegido sin cálculo

- **Fecha / bloque:** 2026-12-05 / Planeación (ADR-004)
- **Qué generó la IA:** propuesta de `create_hypertable(..., INTERVAL '1 day')`, un valor por defecto habitual, sin justificarlo con el volumen del proyecto.
- **Problema y escenario de falla:** con unos 10 GB/día sin comprimir, un *chunk* diario (más índices) supera ampliamente el ~25 % de la RAM que recomienda la pauta de TimescaleDB en una máquina de 16 GB. Las inserciones y consultas recientes dejarían de servirse desde memoria y la latencia de ingesta se degradaría bajo carga.
- **Cómo se detectó:** revisión manual al pedir "usar TimescaleDB cuando es correcto y entender por qué".
- **Refactor aplicado:** intervalo de 6 horas con el cálculo documentado en ADR-004.
- **Regla añadida a CLAUDE.md:** "Toda cifra de dimensionamiento se justifica con un cálculo escrito, no a ojo."
- **¿Automatizada?:** no; la verifica el subagente `streaming-resilience-reviewer`.
