# Fleet Monitor: MVP de monitoreo de flota con IA

[![backend-ci](https://github.com/confixyu/fleet_monitor/actions/workflows/backend-ci.yml/badge.svg?branch=main)](https://github.com/confixyu/fleet_monitor/actions/workflows/backend-ci.yml) [![dashboard-ci](https://github.com/confixyu/fleet_monitor/actions/workflows/dashboard-ci.yml/badge.svg?branch=main)](https://github.com/confixyu/fleet_monitor/actions/workflows/dashboard-ci.yml) [![mobile-ci](https://github.com/confixyu/fleet_monitor/actions/workflows/mobile-ci.yml/badge.svg?branch=main)](https://github.com/confixyu/fleet_monitor/actions/workflows/mobile-ci.yml) [![infra-ci](https://github.com/confixyu/fleet_monitor/actions/workflows/infra-ci.yml/badge.svg?branch=main)](https://github.com/confixyu/fleet_monitor/actions/workflows/infra-ci.yml) [![security-ci](https://github.com/confixyu/fleet_monitor/actions/workflows/security-ci.yml/badge.svg?branch=main)](https://github.com/confixyu/fleet_monitor/actions/workflows/security-ci.yml)

Pipeline de telemetría de alta concurrencia (Kafka → TimescaleDB), agente de IA para consultas en lenguaje natural, dashboard en tiempo real (SSE) y app móvil offline-first, construidos **orquestando la IA** bajo Clean Architecture, DDD y SOLID.

▶️ **Video:** [arquitectura, demostración y entorno de desarrollo con IA](https://youtu.be/O7oHc3HdCRs)

## Contenido

1. [La solución en una imagen](#1-la-solución-en-una-imagen)
2. [Ejecución local](#2-ejecución-local)
3. [Infraestructura como código (IaC)](#3-infraestructura-como-código-iac)
4. [Auditoría de IA](#4-auditoría-de-ia)
5. [Estructura del repositorio](#5-estructura-del-repositorio)
6. [Documentación](#6-documentación)

## 1. La solución en una imagen

```mermaid
flowchart LR
  APP["App conductor<br/>Flutter + SQLite"] -->|"HTTPS lotes + JWT"| ING["ingestion"]
  K6["k6<br/>simulador / carga"] -->|"HTTPS lotes + JWT"| ING
  ING -->|"telemetry.raw.v1"| K[("kafka")]
  K --> PROC["processor<br/>(core: Fleet Tracking)"]
  PROC --> DB[("db<br/>PostgreSQL + TimescaleDB + PostGIS")]
  PROC -->|"vehicle.state-changed.v1<br/>alerts.v1"| K
  K --> API["fleet-api<br/>REST + SSE"]
  API --> DB
  WEB["dashboard<br/>nginx + React + TS"] -->|"/v1/* REST + SSE"| API
  WEB -->|"/v1/chat"| AG["agent<br/>LangGraph"]
  AG -->|"circuit breaker"| API
  AG -->|"circuit breaker"| LLM[["OpenAI<br/>(intercambiable, ADR-019)"]]
```

Servicios de [`infra/docker-compose.yml`](infra/docker-compose.yml): `ingestion`, `processor`, `fleet-api` y `agent` (el mismo proyecto Python, 4 procesos), `dashboard` (nginx que sirve la SPA y hace de proxy hacia `fleet-api` y `agent`), `kafka`, `db` y `k6` (perfil `load`). `kafka-init` y `db-migrate` son tareas de un solo uso: crean los tópicos y aplican las migraciones. El modelo de lenguaje se elige solo por configuración (`LLM_PROVIDER`, `LLM_MODEL`); OpenAI es el proveedor principal y Anthropic está soportado ([ADR-019](docs/02-adr/ADR-019-openai-como-proveedor-llm-principal.md)).

## 2. Ejecución local

### Requisitos

| Herramienta | Para qué |
|---|---|
| Docker con Compose v2 (4 CPU, 6–8 GB de RAM asignados) | Ejecutar todo el sistema |
| `make`, `openssl` | Comandos y generación de claves |
| `uv` y Python | `make device-token`, `make load-tokens`, y desarrollo del backend |
| `python3` | `make verify-load` (solo biblioteca estándar) |
| Una clave de API de OpenAI y un ID de modelo con *tool calling* vigente | Agente de IA (el ID se toma de la documentación del proveedor) |
| `pnpm`, Flutter | Solo para desarrollar el dashboard y la app móvil |
| OpenSpec CLI 2.3 (`npm install -g @fission-ai/openspec@2.3.0`, Node ≥ 22.20) | `make check` incluye `spec-check` |
| Terraform, `tflint`, `checkov` | Solo para `make iac-check` |

### Paso a paso

```bash
make keys                  # dos pares Ed25519 (dispositivos y sesiones) en secrets/, ignorado por git
cp .env.example .env       # nunca se sube al repositorio
```

Edita `.env` y completa al menos:

| Variable | Valor |
|---|---|
| `SEED_OPERATOR_PASSWORD` | Una contraseña larga para el operador semilla |
| `OPENAI_API_KEY` | Tu clave de OpenAI (solo llega al contenedor `agent`) |
| `LLM_MODEL` | ID de un modelo con *tool calling*, según la documentación del proveedor |

Para la demo de alertas, pon también `STOP_ALERT_MINUTES=2` (por defecto son 20 minutos de detención en zona crítica antes de alertar).

```bash
make up                    # genera las contraseñas de la base de datos en secrets/, construye y levanta todo (espera a "healthy")
make ps                    # todos los servicios en "healthy"; kafka-init y db-migrate terminan con código 0
```

Abre **http://localhost:8080** e inicia sesión con `SEED_OPERATOR_EMAIL` (por defecto `operador@example.com`) y `SEED_OPERATOR_PASSWORD`. El mapa muestra los 500 vehículos semilla (`SEED_VEHICLES`), en gris (`offline`) hasta que reciban datos.

| URL / puerto | Servicio |
|---|---|
| http://localhost:8080 | Dashboard (login con el operador semilla de `.env`) |
| http://localhost:8001 | Ingesta de telemetría (app móvil y k6) |
| 127.0.0.1:29092 | Listener de Kafka sin autenticación (solo con `make up-debug`, para depurar) |

Todos los puertos se publican solo en `127.0.0.1` (salvo `INGESTION_BIND`, para un teléfono físico).

### Carga y verificación

```bash
make load-tokens           # un token por dispositivo semilla -> secrets/k6-device-tokens.json (1 día de validez)
make load                  # k6 (perfil load): 200 vehículos, 5 min, 10 % de duplicados y 5 % de errores; falla si no cumple los umbrales
make verify-load           # compara el resumen de k6 con la base de datos (rol de solo lectura verify_ro)
```

Con la carga por defecto, los vehículos pasan a verde en el mapa y, como `STOPPED_SHARE=0.1`, el 10 % se detiene en zonas críticas; con `STOP_ALERT_MINUTES=2` aparece una alerta por vehículo detenido a partir del minuto 2, sin recargar la página. Parámetros del simulador: [`tools/load/README.md`](tools/load/README.md).

El panel de chat del dashboard consulta al `agent` (herramientas de solo lectura sobre `fleet-api`, con *circuit breaker* hacia la API y hacia el LLM); necesita `OPENAI_API_KEY` y `LLM_MODEL`, y sin ellos el chat responde `assistant_unavailable` mientras el mapa sigue en vivo. Verificado en el navegador con el modelo real: la pregunta "¿Qué vehículos llevan detenidos más de 20 minutos en zonas críticas?" devolvió exactamente las 20 placas de la base de datos, y un nombre de zona con instrucciones inyectadas se trató como dato ([verificación de `operational-agent`](openspec/changes/archive/2026-12-05-operational-agent/verification.md)).

`make verify-load` termina con código 0 solo si todo cuadra. Salida de una corrida por defecto (10.218 puntos aceptados por la ingesta):

```
check                               expected       got  result
processor lag                              0         0  ok
rows since run start                   10218     10218  ok
stops with more than one alert             0         0  ok
5xx responses                              0         0  ok
```

En esa corrida: 5.998 peticiones (5.109 válidas, 608 duplicadas y 281 con error, cada una con su `4xx` esperado), p95 de las válidas de 7,9 ms (umbral de 300 ms) y 0 respuestas `5xx` ([verificación](openspec/changes/archive/2026-12-05-load-and-chaos/verification.md)). Si se altera el resumen para esperar un punto más, `verify-load` informa la diferencia y sale con código 1.

### App móvil (emulador)

Con el sistema levantado y un emulador de Android abierto. Los identificadores del dispositivo y su vehículo son UUID de los datos semilla; por ejemplo, los del vehículo con placa `SIM-0500`:

```bash
docker compose -f infra/docker-compose.yml exec -T -e PGPASSWORD="$(cat secrets/verify_ro_password)" db \
  psql -h 127.0.0.1 -U verify_ro -d fleet -A -t \
  -c "SELECT d.id, v.id FROM fleet.devices d JOIN fleet.vehicles v ON v.id = d.vehicle_id WHERE v.plate = 'SIM-0500'"
make device-token DEVICE=<id del dispositivo> VEHICLE=<id del vehículo>   # imprime el token
cd apps/mobile && flutter run --flavor dev --dart-define=INGESTION_URL=http://10.0.2.2:8001
```

En la app, "Configurar dispositivo" permite pegar el token. La app captura posiciones en una cola SQLite, las envía por lotes y muestra los pendientes; sin red conserva la cola y sincroniza al volver. Si el token es inválido, avisa y ofrece "Cambiar token" sin perder los puntos. URL según emulador o dispositivo físico: [local-environment.md §7](docs/03-architecture/local-environment.md#7-conectar-la-app-móvil). Escenario verificado en emulador (12 posiciones sin red, 13 `event_id` distintos en la base, 0 pendientes tras sincronizar): [verificación de `mobile-app`](openspec/changes/archive/2026-12-05-mobile-app/verification.md).

### CI/CD móvil

Dos workflows de GitHub Actions y Fastlane ([docs/07-mobile/mobile-cicd.md](docs/07-mobile/mobile-cicd.md)):

- [`mobile-ci`](.github/workflows/mobile-ci.yml): en cada push a `main` o pull request que toca `apps/mobile/` o `contracts/` (o manualmente), ejecuta `make mobile-test` y compila el APK del flavor `dev`.
- [`mobile-release`](.github/workflows/mobile-release.yml): con una etiqueta `mobile-v*` o manualmente (`workflow_dispatch`), y detrás de la aprobación del entorno `mobile-release`, ejecuta Fastlane. Los *lanes* son `android beta` (AAB `prod` firmado y ofuscado, subido a la pista interna de Google Play) y `android artifact` (el mismo AAB, como artefacto de la CI). iOS queda fuera del alcance.
- Verificado en GitHub: `mobile-ci` pasa en `main`, y `mobile-release` (aprobado en el entorno, con un keystore de demostración) genera el AAB `prod` firmado (53,6 MB) y los símbolos como artefactos. Detalle en [mobile-cicd.md §7](docs/07-mobile/mobile-cicd.md#7-publicación-en-las-tiendas).

### Calidad

```bash
make check             # backend: ruff, mypy --strict, import-linter, pytest, y spec-check (openspec validate + doctor)
make test-integration  # pruebas contra Kafka y TimescaleDB reales (testcontainers)
make dashboard-test    # ESLint, tsc, Vitest
make mobile-test       # dart format, flutter analyze, flutter test
```

### Apagar

```bash
make down          # conserva datos
make clean         # elimina volúmenes (pide confirmación)
```

## 3. Infraestructura como código (IaC)

Terraform para AWS en [`infra/terraform/`](infra/terraform/README.md). **Se valida (`make iac-check` y el workflow `infra-ci`) y no se despliega** (ADR-015): el sistema se ejecuta solo en local con Docker Compose.

| Componente | AWS | Nota |
|---|---|---|
| Red | VPC, subredes públicas y privadas en zonas fijas, NAT, flow logs | Todo lo de datos en subredes privadas |
| Kafka | Amazon MSK con TLS y autenticación IAM | Mismo protocolo que en local |
| Base de datos | EC2 + EBS con TimescaleDB y PostGIS | RDS no ofrece TimescaleDB (ADR-004) |
| Servicios | ECR + ECS Fargate (4 servicios, misma imagen), ALB HTTPS, Service Connect | *Deployment circuit breaker* con rollback |
| Seguridad | KMS (todo cifrado), Secrets Manager, roles IAM mínimos, acceso por SSM sin SSH | |

### Validar

```bash
make iac-check
# equivale a, dentro de infra/terraform:
terraform fmt -check -recursive
terraform init -backend=false
terraform validate
tflint --init && tflint
checkov -d . --framework terraform --compact --quiet --skip-download
```

En CI: [`.github/workflows/infra-ci.yml`](.github/workflows/infra-ci.yml). Cada omisión de `checkov` lleva su justificación escrita junto al recurso y resumida en el [README de Terraform](infra/terraform/README.md).

### Desplegar (documentado, no ejecutado)

```bash
cd infra/terraform
cp dev.tfvars.example dev.tfvars                  # certificado ACM y tag de la imagen
# descomentar el backend S3 en versions.tf
terraform init && terraform plan -var-file=dev.tfvars
terraform apply -var-file=dev.tfvars
aws secretsmanager put-secret-value --secret-id "$(terraform output -raw llm_secret_name)" --secret-string '<clave>'
terraform destroy -var-file=dev.tfvars            # MSK y NAT cobran por hora
```

Lo que queda solo documentado (S3 + CloudFront, WAF, autoescalado, observabilidad administrada): [cloud.md](docs/03-architecture/cloud.md).

## 4. Auditoría de IA

> El proyecto se diseña y construye con un asistente agéntico (Claude Code). El criterio aplicado no es "aceptar o rechazar" lo que propone la IA, sino **someterlo a estándares explícitos** (OWASP, Clean Architecture, DDD, SOLID, la guía de TimescaleDB, cálculos de capacidad) y convertir cada hallazgo en una **regla en `CLAUDE.md`** y, cuando es posible, en una **verificación automática**. Registro completo en [`docs/ai-audit/LOG.md`](docs/ai-audit/LOG.md).

### Caso 1 (seguridad): API key estática compartida → JWT por dispositivo (AUD-003)

| | |
|---|---|
| **Qué propuso la IA** | Autenticar la ingesta con una sola API key (`INGESTION_API_KEY`) para todos los dispositivos, con el `vehicle_id` enviado en el cuerpo del lote, y dejar JWT como "Could". |
| **Por qué es deficiente** | Un teléfono robado o una app descompilada compromete **toda la flota**: cualquiera puede escribir posiciones de cualquier vehículo, no se sabe qué dispositivo envió qué (repudio) y no se puede revocar uno solo. Incumple **OWASP API Security Top 10: API2 (autenticación rota) y API1 (BOLA)**. |
| **Criterio aplicado** | Se exigió un modelo de amenazas **STRIDE** antes de aceptar cualquier mecanismo. La clave compartida falló en suplantación, repudio y elevación de privilegios. |
| **Refactor forzado** | JWT por dispositivo firmado con **Ed25519**, con `sub`, `vid`, `aud`, `iss` y `exp`, y una **allowlist de algoritmos** (RFC 8725, buenas prácticas de JWT). Además: **el contrato del lote ya no contiene `vehicle_id`** y rechaza campos extra, así que la suplantación es imposible por construcción (AUD-006). En la misma revisión se separaron las claves de dispositivos y de sesiones para que `fleet-api` no pueda emitir tokens de dispositivo (AUD-005). |
| **Cómo se verifica** | Casos de abuso como pruebas (token vencido, `alg=none`, `aud` equivocado, lote con `vehicle_id` → `401`/`422`); errores de seguridad dentro del 5 % de k6; ejemplo inválido en `contracts/examples/` rechazado por el esquema; subagente `security-reviewer`. |

### Caso 2 (escalabilidad): tiempo real 1:1 → agregación por segundo (AUD-004)

| | |
|---|---|
| **Qué propuso la IA** | Un gateway que reenvía **cada** evento `vehicle.state-changed` a **cada** navegador por SSE, autenticado "con JWT" sin precisar cómo. |
| **Por qué es deficiente** | A la escala de diseño (1.000 actualizaciones/s), cada navegador recibiría 1.000 mensajes por segundo: la UI se congela y el ancho de banda crece con operadores × vehículos. Además, `EventSource` no admite cabeceras de autenticación, lo que empuja a poner el token en la URL, donde queda en logs, historial y proxies. |
| **Criterio aplicado** | Todo flujo hacia clientes se **dimensiona contra el cálculo de capacidad** ([requirements.md §4](docs/01-problem/requirements.md#4-capacidad-cálculo-de-referencia)), y ningún secreto viaja en URLs. |
| **Refactor forzado** | *Coalescing* en `fleet-api`: se guarda el último estado de cada vehículo y se emite como máximo un `vehicles.updated` por segundo; `snapshot` al conectar; alertas sin agregación y con `id` para `Last-Event-ID`; sesión en cookie `HttpOnly`, `Secure`, `SameSite=Strict` ([ADR-006](docs/02-adr/ADR-006-tiempo-real-sse.md)). |
| **Cómo se verifica** | Prueba: con N eventos de entrada en un segundo, sale como máximo un evento por cliente; demo con cientos de vehículos; prueba de que `/v1/stream` sin cookie responde `401`. |

### Caso 3 (datos): intervalo de *chunk* "por defecto" → dimensionado con cálculo (AUD-001)

| | |
|---|---|
| **Qué propuso la IA** | `create_hypertable(..., INTERVAL '1 day')`, un valor típico, sin relación con el volumen del proyecto. |
| **Por qué es deficiente** | Con unos 10 GB/día sin comprimir, un *chunk* diario con sus índices supera ampliamente el ~25 % de la RAM que recomienda la guía de TimescaleDB (en una máquina de 16 GB). Las inserciones y las consultas recientes dejarían de servirse desde memoria justo bajo carga. |
| **Criterio aplicado** | "Usar TimescaleDB **cuando es correcto y saber por qué**": se exigió justificar cada tabla con 5 criterios de serie de tiempo y cada cifra con un cálculo. |
| **Refactor forzado** | *Chunks* de 6 h con el cálculo documentado; compresión a los 7 días (más que la ventana offline de 24 h, para que los datos tardíos no caigan en *chunks* comprimidos); solo `telemetry_points` es hypertable (el estado actual, las alertas y los datos maestros son tablas normales) ([ADR-004](docs/02-adr/ADR-004-persistencia-timescaledb-postgis.md)). |
| **Cómo se verifica** | Regla en `CLAUDE.md` ("toda cifra de dimensionamiento se justifica con un cálculo escrito"); `streaming-resilience-reviewer` la audita. |

### Caso 4 (resiliencia): una corrección que descartaba mensajes de Kafka (AUD-012)

| | |
|---|---|
| **Qué propuso la IA** | Para que el *processor* no saliera del grupo de consumo durante una caída de la base de datos, pausó las particiones **una sola vez** y siguió llamando a `getmany(timeout_ms=0)`, descartando lo que devolviera. |
| **Por qué es deficiente** | Tras un rebalanceo durante la caída (otro procesador se une o se reinicia), el cliente entrega las particiones reasignadas sin pausar. `getmany` leía esos mensajes, los descartaba y avanzaba la posición; al volver la base de datos, el siguiente *commit* confirmaba un offset posterior y esos mensajes **no se persistían nunca**. La corrección de un problema de disponibilidad creaba una pérdida de datos, contraria a "commit solo después de persistir". |
| **Criterio aplicado** | Revisión con el subagente `streaming-resilience-reviewer`, que verificó el mecanismo en el código instalado de la librería en lugar de fiarse de la descripción. |
| **Refactor forzado** | Antes de cada lectura de la espera se vuelven a pausar las particiones asignadas que no lo estén; si llegan mensajes de todos modos, se hace `seek` al primer offset recibido; al recuperarse solo se reanudan las particiones pausadas que sigan asignadas. |
| **Cómo se verifica** | Pruebas de rebalanceo durante la caída: una unitaria (cambio de asignación) y una de integración con un segundo consumidor que se une sin perder ninguno de los 30 mensajes; ambas fallan al revertir la corrección. Regla en `CLAUDE.md`: toda lectura de Kafka cuyo resultado no se procese se hace con las particiones pausadas o devolviendo la posición con `seek`. |

### Caso 5 (dominio): invariante protegida en un camino y olvidada en otro (AUD-013)

| | |
|---|---|
| **Qué propuso la IA** | Protegió la invariante I4 (solo los puntos en vivo generan alertas) en `VehicleTracking.apply`, el camino del consumo, pero el barrido periódico (*sweeper*) evaluaba las detenciones prolongadas sin esa guarda. Las pruebas de I4 solo ejercitaban `apply`. |
| **Por qué es deficiente** | Un teléfono que se reconecta y sincroniza 40 minutos de una detención ocurrida horas antes deja la detención abierta sin alerta (los puntos son diferidos) y un `last_received_at` reciente. En el siguiente barrido, el vehículo era candidato y se emitía una alerta "en vivo" por una detención pasada, contra la spec de alertas ("Sin alertas por datos pasados"). Una regla de negocio vivía en un camino y no en el agregado. |
| **Criterio aplicado** | DDD: las invariantes se protegen en el agregado por **todos** los caminos que lo modifican, y los caminos secundarios usan los mismos predicados. `architecture-guardian` recorrió esos caminos en `/review`. |
| **Refactor forzado** | Un único método de dominio, `VehicleTracking.sweep`, reemplaza a las dos operaciones del barrido y solo alerta si el último punto aplicado fue en vivo, con el mismo predicado `is_live` que usa el consumo. |
| **Cómo se verifica** | La prueba `test_a_deferred_sync_of_a_past_stop_in_a_critical_zone_raises_no_alert` falló con el código original y ahora pasa. Regla en `CLAUDE.md`: cada invariante se prueba por todos los caminos que la modifican. |

### Caso 6 (verificación): integraciones dadas por buenas con pruebas simuladas (AUD-014)

| | |
|---|---|
| **Qué propuso la IA** | En el dashboard, nginx con `Referrer-Policy: no-referrer` y MapLibre cargado desde el build de Vite sin ocuparse de su *web worker*; el mapa se probó solo con un adaptador falso y las tareas se marcaron hechas con todas las pruebas en verde. En la app móvil, ubicación con el proveedor *fused* de Google Play y un estado "no autorizado" sin salida. |
| **Por qué es deficiente** | Con el sistema levantado, el mapa no servía: las teselas de OpenStreetMap respondían 403 (bloquea a los navegadores sin `Referer`) y los vehículos no se dibujaban ("Worker failed to load": Vite no emite el *worker* y nginx servía `.mjs` como `application/octet-stream`). En el emulador, rechazar el consentimiento "Location Accuracy" detenía la captura, y un token inválido solo se podía cambiar borrando los datos de la app y, con ellos, la cola de puntos. Las pruebas de la IA no podían verlo: simulaban justo lo que fallaba. |
| **Criterio aplicado** | Lo que una prueba simula con un doble (mapa, WebGL, workers, ubicación, servicios de terceros) se verifica en el navegador o el dispositivo real con el sistema levantado, leyendo la consola o los logs. |
| **Refactor forzado** | `strict-origin-when-cross-origin` en el documento (la API mantiene `no-referrer`); el *worker* se importa como asset con `?url` y se pasa a `setWorkerUrl`; nginx declara el tipo de `.mjs`; ubicación con `forceLocationManager: true`; botón "Cambiar token" que borra solo el token. |
| **Cómo se verifica** | Escenarios manuales registrados en la [verificación de `operator-dashboard`](openspec/changes/archive/2026-12-05-operator-dashboard/verification.md) y la de [`mobile-app`](openspec/changes/archive/2026-12-05-mobile-app/verification.md) (mapa con teselas y vehículos que cambian de color; cola conservada tras el `401`); prueba de widget del cambio de token, vista fallar antes. Regla en `CLAUDE.md` (AUD-014). |

### Resumen de hallazgos

| ID | Tipo | La IA propuso | Estándar aplicado | Detección |
|---|---|---|---|---|
| [AUD-001](docs/ai-audit/LOG.md#aud-001-intervalo-de-chunk-de-timescaledb-elegido-sin-cálculo) | Escalabilidad | *Chunk* de 1 día sin cálculo | Guía de TimescaleDB, cálculo de capacidad | Revisión con criterio |
| [AUD-002](docs/ai-audit/LOG.md#aud-002-zonas-de-disponibilidad-consultadas-dinámicamente-en-terraform) | IaC / estabilidad | Zonas de disponibilidad dinámicas en Terraform | Infraestructura determinista | `checkov` |
| [AUD-003](docs/ai-audit/LOG.md#aud-003-ingesta-autenticada-con-una-api-key-estática-compartida) | Seguridad | API key compartida + `vehicle_id` en el cuerpo | OWASP API1/API2, STRIDE | Modelo de amenazas |
| [AUD-004](docs/ai-audit/LOG.md#aud-004-tiempo-real-con-reenvío-11-de-eventos-al-navegador) | Escalabilidad / seguridad | SSE 1:1 sin agregación; token en la URL | Cálculo de capacidad; secretos fuera de URLs | Contraste con la capacidad |
| [AUD-005](docs/ai-audit/LOG.md#aud-005-un-solo-par-de-claves-para-firmar-tokens-de-dispositivos-y-sesiones-de-operadores) | Seguridad | Un solo par de claves para todo | Mínimo privilegio, una clave por propósito | Revisión de secretos por contenedor |
| [AUD-006](docs/ai-audit/LOG.md#aud-006-protección-contra-suplantación-de-vehículo-por-verificación-en-tiempo-de-ejecución-en-vez-de-por-diseño) | Seguridad / diseño | Verificar `vehicle_id` en tiempo de ejecución | Seguro por diseño (OWASP API1) | Revisión del contrato |
| [AUD-007](docs/ai-audit/LOG.md#aud-007-detección-de-sin-señal-con-la-hora-del-evento) | Corrección de datos | "Sin señal" según el reloj del dispositivo | Hora del evento frente a hora de recepción (value objects distintos) | Revisión de consistencia |
| [AUD-008](docs/ai-audit/LOG.md#aud-008-reglas-obligatorias-configuradas-como-guía-opcional-de-openspec) | Proceso / herramientas | Reglas obligatorias como guía opcional de OpenSpec | Reglas obligatorias solo en `CLAUDE.md` y controles que se ejecutan | `architecture-guardian` |
| [AUD-009](docs/ai-audit/LOG.md#aud-009-reglas-de-openspec-descartadas-en-silencio-por-yaml-sin-comillas) | Proceso / herramientas | Regla de OpenSpec con YAML sin comillas, descartada en silencio | Comprobar que la herramienta carga la configuración | `make spec-check` con `openspec doctor` |
| [AUD-010](docs/ai-audit/LOG.md#aud-010-comentario-que-afirma-un-comportamiento-que-el-código-no-cumple) | Seguridad | Comentario "se autentica antes de leer" que el código no cumplía | B1: autenticar antes de leer el cuerpo; comentarios respaldados por pruebas | `security-reviewer`, pruebas de abuso |
| [AUD-011](docs/ai-audit/LOG.md#aud-011-tareas-marcadas-como-hechas-sin-haber-visto-fallar-la-prueba-primero) | Proceso / pruebas | Tareas marcadas hechas sin ver fallar la prueba | Prueba primero; revertir la línea clave para demostrarla | Informe del implementador, `/review` |
| [AUD-012](docs/ai-audit/LOG.md#aud-012-una-corrección-de-resiliencia-que-descartaba-mensajes-leídos-de-kafka) | Resiliencia | Pausa única de particiones que descartaba mensajes tras un rebalanceo | "Commit solo después de persistir"; pruebas de rebalanceo | `streaming-resilience-reviewer` |
| [AUD-013](docs/ai-audit/LOG.md#aud-013-invariante-protegida-en-un-camino-del-agregado-y-olvidada-en-otro) | Dominio | Invariante I4 protegida en el consumo, no en el barrido | DDD: invariantes en el agregado por todos los caminos | `architecture-guardian`, prueba del barrido |
| [AUD-014](docs/ai-audit/LOG.md#aud-014-integraciones-del-navegador-y-del-dispositivo-dadas-por-buenas-con-pruebas-que-las-simulan) | Verificación | Mapa y ubicación probados solo con dobles; fallaban en el navegador y el dispositivo | Verificar en entorno real lo que la prueba simula | Escenarios manuales con la consola |
| [AUD-015](docs/ai-audit/LOG.md#aud-015-proxy-con-el-nombre-del-servicio-resuelto-una-sola-vez-al-arrancar) | Resiliencia | nginx resolvía el nombre del agente una vez al arrancar; tras recrearlo, el chat iba a otro contenedor | Resolver con el DNS de Docker en cada petición (`resolver` + variable) | Recrear el servicio de destino y comprobar la ruta |

Cada hallazgo de `/review` se registra con `/audit-entry` y se agrega a esta tabla; los casos 4 a 6 salen de la implementación.

### Cómo se orquesta la IA (resumen)

Contexto escrito (`CLAUDE.md` por componente, ADRs, glosario, documentos de diseño) → **change de OpenSpec** propuesto y aprobado antes de codificar (`/openspec-propose`) → implementación con prueba primero (`/openspec-apply-change`) → **hooks** en cada edición (protección de archivos, formato, lint) → verificaciones (`make check`) → **subagentes revisores** con contexto limpio (`architecture-guardian`, `streaming-resilience-reviewer`, `security-reviewer`) → revisión humana → registro de auditoría y nueva regla (`/audit-entry`) → archivo del change (`/openspec-archive-change`) y un solo commit → **CI determinista** (`import-linter`, `mypy --strict`, pruebas, contratos, `checkov`, `gitleaks`, `trivy`) en cada push. Detalle: [ai-development-workflow.md](docs/10-ai-workflow/ai-development-workflow.md).

## 5. Estructura del repositorio

```
├── CLAUDE.md               # reglas para Claude Code (+ uno por componente)
├── .claude/                # subagentes revisores, comandos, hooks y skills de OpenSpec
├── .agents/skills/         # skills de OpenSpec (generadas por openspec init)
├── openspec/               # desarrollo guiado por specs: config.yaml, specs/ y changes/
├── contracts/              # JSON Schema + AsyncAPI: fuente de verdad de los mensajes
├── services/backend/       # Python: ingestion, processor, fleet_api, agent (4 procesos)
├── apps/dashboard/         # React + TypeScript (+ nginx.conf)
├── apps/mobile/            # Flutter (+ fastlane/)
├── tools/load/             # k6: simulador, carga y verificación (verify.py)
├── tests/system/           # comprobaciones del entorno local
├── infra/                  # docker-compose, migraciones, semillas, terraform/
├── docs/                   # documentación formal
└── .github/workflows/      # CI: backend-ci, infra-ci, security-ci, mobile-ci, mobile-release
```

## 6. Documentación

Visión completa en un solo documento: **[design doc](docs/design-doc.md)**. Índice completo: **[docs/README.md](docs/README.md)**: requisitos, 18 ADRs, arquitectura (C4, DDD, flujos, resiliencia), seguridad, datos y contratos, pruebas, móvil, agente, operación y metodología con IA.
