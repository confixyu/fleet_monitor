# Fleet Monitor: MVP de monitoreo de flota con IA

Pipeline de telemetría de alta concurrencia (Kafka → TimescaleDB), agente de IA para consultas en lenguaje natural, dashboard en tiempo real (SSE) y app móvil offline-first, construidos **orquestando la IA** bajo Clean Architecture, DDD y SOLID.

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
  K6["k6<br/>simulador / carga / caos"] -->|"HTTPS lotes + JWT"| ING
  ING -->|"telemetry.raw.v1"| K[("Kafka")]
  K --> PROC["processor<br/>(core: Fleet Tracking)"]
  PROC --> DB[("PostgreSQL<br/>TimescaleDB + PostGIS")]
  PROC -->|"vehicle.state-changed.v1<br/>alerts.v1"| K
  K --> API["fleet-api<br/>REST + SSE"]
  API --> DB
  WEB["Dashboard<br/>React + TS"] -->|"SSE / REST"| API
  WEB -->|"chat"| AG["agent<br/>LangGraph"]
  AG -->|"circuit breaker"| API
  AG -->|"circuit breaker"| LLM[["Claude<br/>(intercambiable)"]]
```

## 2. Ejecución local

### Requisitos

| Herramienta | Para qué |
|---|---|
| Docker con Compose v2 (4 CPU, 6–8 GB de RAM asignados) | Ejecutar todo el sistema |
| `make`, `openssl` | Comandos y generación de claves |
| `uv`, `pnpm`, Flutter | Solo para desarrollar (backend, dashboard, móvil) |
| OpenSpec CLI 2.3 (`npm install -g @fission-ai/openspec@2.3.0`, Node ≥ 22.20) | Desarrollo guiado por specs |
| `k6` | Opcional: también corre en contenedor |

### Levantar el sistema

```bash
cp .env.example .env
#   Completar: ANTHROPIC_API_KEY, SEED_OPERATOR_PASSWORD
#   Para la demo: STOP_ALERT_MINUTES=2
make keys          # dos pares Ed25519 (dispositivos y sesiones) en secrets/, ignorado por git
make up            # Kafka, PostgreSQL, migraciones, 4 servicios y dashboard
make ps            # todos los servicios en "healthy"
```

| URL / puerto | Servicio |
|---|---|
| http://localhost:8080 | Dashboard (login con el operador semilla de `.env`) |
| http://localhost:8001 | Ingesta de telemetría (app móvil y k6) |
| 127.0.0.1:8081 | UI de Kafka (`--profile debug`) |

### Carga, caos y verificación

```bash
make load              # k6: cientos de vehículos, 10 % duplicados, 5 % errores; falla si no cumple umbrales
make verify-load       # verifica en la base de datos: cero pérdidas, cero duplicados, DLQ esperada
./tools/chaos/run.sh   # carga + caída de servicios + verificación
```

### Calidad (lo mismo que ejecuta la CI)

```bash
make check             # backend: ruff, mypy --strict, import-linter, pytest
make dashboard-test    # ESLint, tsc, Vitest
make mobile-test       # dart format, flutter analyze, flutter test
make iac-check         # terraform fmt/validate, tflint, checkov
make evals             # evals del agente con el modelo real
```

### App móvil

```bash
make device-token DEVICE=<id-semilla> VEHICLE=<id-semilla>   # se habilita con el change `walking-skeleton`; hasta entonces avisa y sale con error
cd apps/mobile && flutter run --flavor dev --dart-define=INGESTION_URL=http://10.0.2.2:8001
```

URL según emulador o dispositivo físico: [local-environment.md §7](docs/03-architecture/local-environment.md#7-conectar-la-app-móvil).

### Apagar

```bash
make down          # conserva datos
make clean         # elimina volúmenes (pide confirmación)
```

## 3. Infraestructura como código (IaC)

Terraform para AWS en [`infra/terraform/`](infra/terraform/README.md). **Se valida en CI en cada cambio y no se despliega** (ADR-015): la ejecución del MVP es local.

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

En CI: [`.github/workflows/infra-ci.yml`](.github/workflows/infra-ci.yml). Último análisis con `checkov`: **223 controles aprobados, 0 fallos**, 16 omisiones justificadas en el código.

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

> El proyecto se diseña y construye con un asistente agéntico (Claude, y Claude Code como IDE). El criterio aplicado no es "aceptar o rechazar" lo que propone la IA, sino **someterlo a estándares explícitos** (OWASP, Clean Architecture, DDD, SOLID, la guía de TimescaleDB, cálculos de capacidad) y convertir cada hallazgo en una **regla en `CLAUDE.md`** y, cuando es posible, en una **verificación automática**. Registro completo en [`docs/ai-audit/LOG.md`](docs/ai-audit/LOG.md).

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

### Resumen de hallazgos

| ID | Tipo | La IA propuso | Estándar aplicado | Detección |
|---|---|---|---|---|
| [AUD-001](docs/ai-audit/LOG.md#aud-001-intervalo-de-chunk-de-timescaledb-elegido-sin-cálculo) | Escalabilidad | *Chunk* de 1 día sin cálculo | Guía de TimescaleDB, cálculo de capacidad | Revisión con criterio |
| [AUD-002](docs/ai-audit/LOG.md#aud-002-zonas-de-disponibilidad-consultadas-dinámicamente-en-terraform) | IaC / estabilidad | Zonas de disponibilidad dinámicas en Terraform | Infraestructura determinista | `checkov` |
| [AUD-003](docs/ai-audit/LOG.md#aud-003-ingesta-autenticada-con-una-api-key-estática-compartida) | Seguridad | API key compartida + `vehicle_id` en el cuerpo | OWASP API1/API2, STRIDE | Modelo de amenazas |
| [AUD-004](docs/ai-audit/LOG.md#aud-004-tiempo-real-con-reenvío-11-de-eventos-al-navegador) | Escalabilidad / seguridad | SSE 1:1 sin agregación; token en la URL | Cálculo de capacidad; secretos fuera de URLs | Contraste con la capacidad |
| [AUD-005](docs/ai-audit/LOG.md#aud-005-un-solo-par-de-claves-para-firmar-tokens-de-dispositivos-y-sesiones-de-operadores) | Seguridad | Un solo par de claves para todo | Mínimo privilegio, una clave por propósito | Revisión de secretos por contenedor |
| [AUD-006](docs/ai-audit/LOG.md#aud-006-protección-contra-suplantación-de-vehículo-por-verificación-en-tiempo-de-ejecución-en-vez-de-por-diseño) | Seguridad / diseño | Verificar `vehicle_id` en tiempo de ejecución | Seguro por diseño (OWASP API1) | Revisión del contrato |
| [AUD-007](docs/ai-audit/LOG.md#aud-007-detección-de-sin-señal-con-la-hora-del-evento) | Corrección de datos | "Sin señal" según el reloj del dispositivo | Hora del evento frente a hora de recepción (DDD: value objects distintos) | Revisión de consistencia |

Durante la implementación con Claude Code, cada hallazgo de `/review` se registra con `/audit-entry` y se agrega a esta tabla.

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
├── apps/dashboard/         # React + TypeScript
├── apps/mobile/            # Flutter (+ fastlane/)
├── tools/load/             # k6
├── infra/                  # docker-compose, migraciones, semillas, terraform/
├── docs/                   # documentación formal
└── .github/workflows/      # CI: backend, dashboard, móvil, contratos, infraestructura, seguridad
```

## 6. Documentación

Visión completa en un solo documento: **[design doc](docs/design-doc.md)**. Índice completo: **[docs/README.md](docs/README.md)**: requisitos, 18 ADRs, arquitectura (C4, DDD, flujos, resiliencia), seguridad, datos y contratos, pruebas, móvil, agente, operación y metodología con IA.
