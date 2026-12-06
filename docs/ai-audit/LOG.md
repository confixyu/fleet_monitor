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

## AUD-015: Proxy con el nombre del servicio resuelto una sola vez al arrancar

- **Fecha / bloque:** 2026-12-05 / change `operational-agent`, nginx del dashboard
- **Qué generó la IA:** `proxy_pass http://agent:8000` y `proxy_pass http://fleet-api:8000` con el nombre literal del servicio de Compose. Con ese estilo, nginx resuelve la dirección una sola vez, al arrancar. Para que arrancara, añadió además una dependencia `dashboard → agent`.
- **Problema y escenario de falla:**
  - Al recrear el contenedor del agente (por ejemplo, para cambiar su configuración), su IP cambió.
  - nginx siguió enviando `/v1/chat` a la dirección antigua, ahora de otro servicio de la misma red, que respondió `401`.
  - El agente no recibió la petición y el chat mostró "Tu sesión no permite usar el asistente".
  - Con otro reparto de direcciones, el tráfico de un servicio con datos de sesión habría llegado a un contenedor ajeno.
- **Cómo se detectó:** en la verificación en el navegador (tarea 6.2), al no encontrar la petición en los logs del agente y comparar su IP con la que tenía nginx.
- **Refactor aplicado:**
  - `resolver 127.0.0.11 valid=10s` (DNS de Docker) y `proxy_pass` con variable (`$agent_upstream`, `$fleet_api_upstream`), así nginx resuelve en cada petición con una caché de 10 s.
  - Verificado recreando el agente: la petición sigue llegando a él.
- **Regla añadida a CLAUDE.md:** "(AUD-015) Un proxy hacia un servicio de Compose resuelve el nombre en cada petición (`resolver` + `proxy_pass` con variable), nunca una sola vez al arrancar; se verifica recreando el servicio de destino."
- **¿Automatizada?:** no; se verifica a mano recreando el servicio de destino en la verificación de cada change que toque nginx.

---

## AUD-014: Integraciones del navegador y del dispositivo dadas por buenas con pruebas que las simulan

- **Fecha / bloque:** 2026-12-05 / change `operator-dashboard` (mapa del dashboard y nginx) y change `mobile-app` (ubicación y token en Android)
- **Qué generó la IA:**
  - Configuró nginx con `Referrer-Policy: no-referrer`.
  - Cargó MapLibre 6 desde el build de Vite sin ocuparse de su *web worker*.
  - Probó el mapa solo con un adaptador falso, sin WebGL ni red, y marcó las tareas como hechas con todas las pruebas en verde.
- **Problema y escenario de falla:** con el sistema levantado, el mapa no servía para nada:
  - **Teselas:** OpenStreetMap respondía 403 "Access blocked" a cada tesela, porque su política bloquea los navegadores que no envían `Referer`.
  - **Vehículos:** no se dibujaba ninguno ("Worker failed to load"). MapLibre busca su *worker* junto a su propio módulo, un archivo que Vite no emite, y además nginx servía `.mjs` como `application/octet-stream`, que el navegador rechaza para un módulo.
  - **Lo que sí funcionaba:** el resto del dashboard (login, SSE, alertas). Por eso las 33 pruebas y la revisión de tres agentes no lo detectaron.
- **Cómo se detectó:** en la verificación manual (tarea 6.2). Primero con la captura del usuario y después leyendo la consola del navegador real.
- **Refactor aplicado:**
  - El documento usa `strict-origin-when-cross-origin`, que envía a terceros solo el origen. Las respuestas de la API mantienen `no-referrer`.
  - `maplibre-gl-worker.mjs` se importa como asset con `?url` y se pasa a `setWorkerUrl`, la API pública de MapLibre.
  - nginx declara `types { text/javascript mjs; }`.
  - Verificado en Chrome: teselas visibles y vehículos que cambian de color con la carga.
- **Segunda aparición, en la app móvil (verificación en el emulador):**
  - **Captura detenida por un consentimiento:** `geolocator` usaba el proveedor *fused* de Google Play, que pide el consentimiento "Location Accuracy" al iniciar; si el conductor lo rechazaba, la captura se detenía. Corrección: `forceLocationManager: true`.
  - **Sin salida del estado "no autorizado":** el aviso pedía revisar el token, pero ninguna pantalla permitía cambiarlo sin borrar los datos de la app y, con ellos, la cola. Corrección: botón "Cambiar token", que borra solo el token, con su prueba de widget.
  - **Por qué las pruebas no lo vieron:** la fuente de ubicación no tenía prueba, porque requiere el plugin nativo, y la prueba de "no autorizado" no comprobaba cómo salir de ese estado.
- **Regla añadida a CLAUDE.md:** "(AUD-014) Lo que una prueba simula con un doble (mapa, WebGL, workers, ubicación, almacenamiento seguro, servicios de terceros) se verifica en el navegador o el dispositivo real con el sistema levantado antes de cerrar el change: consola o logs sin errores, la función visible y una salida de cada estado de error."
- **¿Automatizada?:** no; queda en la verificación manual de cada change con interfaz (tarea de escenarios manuales), revisando la consola.

---

## AUD-013: Invariante protegida en un camino del agregado y olvidada en otro

- **Fecha / bloque:** 2026-12-05 / change `fleet-tracking-domain`, *sweeper*
- **Qué generó la IA:** protegió la invariante I4 (solo los puntos en vivo generan alertas) en `VehicleTracking.apply`, el camino del consumo, pero el barrido periódico evaluaba las detenciones prolongadas sin esa guarda. Las pruebas de I4 solo ejercitaban `apply`.
- **Problema y escenario de falla:** un teléfono sincroniza al reconectar 40 minutos de una detención en zona crítica ocurrida horas antes. Los puntos son diferidos y `apply` no alerta, pero dejan `last_received_at` reciente y la detención abierta sin alerta. En el siguiente barrido (≤ 30 s), el *sweeper* encontraba al vehículo como candidato y generaba una alerta "en vivo" por una detención pasada, en contra de la spec `fleet-alerts` ("Sin alertas por datos pasados", MUST NOT).
- **Cómo se detectó:** `architecture-guardian` durante `/review`, al recorrer los caminos que modifican el agregado.
- **Refactor aplicado:**
  - Un único método de dominio, `VehicleTracking.sweep(now, config, policies)`, reemplaza a `mark_offline` y a `evaluate_prolonged_stop` en el barrido.
  - El barrido solo alerta si el último punto aplicado fue en vivo, según el mismo predicado que usa el consumo: `is_live(last_received_at, last_seen_at)` en `classification.py`. El usuario aprobó derivarlo de datos ya guardados, sin columna nueva.
  - La prueba `test_a_deferred_sync_of_a_past_stop_in_a_critical_zone_raises_no_alert` falló con el código original y ahora pasa.
- **Regla añadida a CLAUDE.md:** "(AUD-013) Cada invariante del agregado se prueba por todos los caminos que lo modifican (consumo y barrido), no solo por el principal; las reglas de un camino secundario usan los mismos predicados del dominio."
- **¿Automatizada?:** sí, con la prueba del barrido con datos diferidos; la regla general se revisa a mano en `/review`.

---

## AUD-012: Una corrección de resiliencia que descartaba mensajes leídos de Kafka

- **Fecha / bloque:** 2026-12-05 / change `walking-skeleton`, procesador (corrección del hallazgo R6 de la revisión)
- **Qué generó la IA:** para que el consumidor no saliera del grupo de Kafka durante una caída de la base de datos, pausó las particiones **una sola vez** y siguió llamando a `getmany(timeout_ms=0)`, descartando lo que devolviera.
- **Problema y escenario de falla:** tras un rebalanceo durante la caída (se une o se reinicia otro procesador), aiokafka entrega las particiones reasignadas sin pausar. `getmany` leía sus mensajes, los descartaba y avanzaba la posición; al volver la base de datos, el siguiente commit confirmaba un offset posterior y esos mensajes **nunca se persistían**. La corrección de un problema de disponibilidad introdujo una pérdida de datos.
- **Cómo se detectó:** `streaming-resilience-reviewer` en la re-revisión, verificando el mecanismo en el código instalado de aiokafka 0.15 (`subscription_state.py`).
- **Refactor aplicado:**
  - En `processor/interfaces/kafka/consumer.py`, antes de cada `getmany` de la espera se vuelven a pausar todas las particiones asignadas que no lo estén.
  - Si `getmany` devuelve mensajes de todos modos, se hace `seek` al primer offset recibido.
  - Al recuperarse solo se reanudan las particiones pausadas por la caída que sigan asignadas.
  - Tras cada rebalanceo, las listas de pausadas se recortan a la asignación real.
  - Pruebas: un cambio de asignación a mitad de la caída (unitaria) y un segundo consumidor que se une durante la caída sin perder ninguno de los 30 mensajes (integración). Al revertir la corrección, ambas fallan.
- **Regla añadida a CLAUDE.md:** "(AUD-012) Toda lectura de Kafka cuyo resultado no se procese debe hacerse con las particiones pausadas o devolver la posición con `seek`; cualquier cambio en el bucle del consumidor lleva una prueba de rebalanceo."
- **¿Automatizada?:** sí, con las pruebas de rebalanceo durante la caída (`test_records_of_a_partition_assigned_during_an_outage_are_kept_for_recovery` y `test_member_joining_during_an_outage_loses_no_message`).

---

## AUD-011: Tareas marcadas como hechas sin haber visto fallar la prueba primero

- **Fecha / bloque:** 2026-12-05 / change `walking-skeleton`, tareas 3.5, 5.3 y 5.4
- **Qué generó la IA:** en la 5.3 (persistencia en la hypertable) y la 5.4 (consumidor de Kafka) escribió el código antes que las pruebas; en la 3.5 (logs sin coordenadas) las pruebas pasaron a la primera porque el comportamiento ya existía. Aun así marcó las tres tareas `[x]` sin salvedad, aunque `tasks.md` exige "la prueba primero, que debe fallar".
- **Problema y escenario de falla:** una prueba que nunca se vio fallar puede no detectar nada. Si el consumidor dejara de confirmar después de persistir, nadie había comprobado que la prueba lo notaría.
- **Cómo se detectó:** el informe del propio agente implementador, confirmado por `architecture-guardian` durante `/review`.
- **Refactor aplicado:** al corregir la revisión se revirtieron temporalmente las líneas clave y se comprobó que las pruebas fallan: sin la pausa por caída fallan 2 pruebas, con `_pause` vacío fallan 11 y con el commit antes de persistir fallan 14. Después se restauró el código y se comprobó que el archivo quedaba idéntico. Los informes de los agentes declaran ahora qué pruebas se vieron fallar y cuáles no.
- **Regla añadida a CLAUDE.md:** "(AUD-011) Una tarea solo se marca `[x]` si su prueba se vio fallar antes de implementar; si se escribió después, se demuestra revirtiendo temporalmente la línea clave, y el informe lo declara."
- **¿Automatizada?:** no; se revisa a mano en `/review` y en el informe de cada tarea.

---

## AUD-010: Comentario que afirma un comportamiento que el código no cumple

- **Fecha / bloque:** 2026-12-05 / change `walking-skeleton`, ingesta
- **Qué generó la IA:** un comentario en el router decía "The body is read only after authentication succeeded", pero el middleware de límite de cuerpo leía y descomprimía hasta 1 MB **antes** de la autenticación.
- **Problema y escenario de falla:** un cliente sin token recibía 413, 415 o 400 en lugar de 401 (en contra de la spec B1) y podía forzar la descompresión de 1 MB por petición sin credenciales, una vía de denegación de servicio. El comentario hacía que cualquier lector, humano o IA, diera la propiedad por garantizada.
- **Cómo se detectó:** `architecture-guardian` y `security-reviewer` durante `/review`.
- **Refactor aplicado:**
  - El middleware (`ingestion/interfaces/http/body_limit.py`) lee el cuerpo solo cuando la ruta lo pide, después de autenticar.
  - Responde 401 de inmediato a POST, PUT y PATCH sin `Bearer`.
  - Aplica un tiempo máximo de lectura de 10 s (408).
  - Uvicorn usa `--limit-concurrency` y `--timeout-graceful-shutdown`.
  - Pruebas de abuso: 2 MB sin token → 401 sin leer ningún byte; bomba gzip sin token → 401 sin descomprimir. Se corrigió el comentario.
- **Regla añadida a CLAUDE.md:** "(AUD-010) Un comentario que afirma una propiedad de seguridad o de orden (por ejemplo, 'se autentica antes de leer') debe estar respaldado por una prueba que falle si la propiedad se rompe; si no hay prueba, no se escribe el comentario."
- **¿Automatizada?:** en parte, con las pruebas de abuso de B1; la regla general se revisa a mano.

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
