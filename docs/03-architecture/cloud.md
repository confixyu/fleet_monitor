# Arquitectura de nube objetivo (AWS), solo documentación

> El MVP corre **solo en local** con Docker Compose (ADR-015). Este documento describe la arquitectura de nube objetivo. Su núcleo está implementado como **Terraform mínimo validado en CI, sin desplegar**, en `infra/terraform/`. Lo que no está en el Terraform (S3 + CloudFront, WAF, autoescalado, observabilidad administrada) queda solo documentado.

## Diagrama

```mermaid
flowchart TB
  subgraph Clients["Clientes"]
    MOB["App conductor<br/>(Flutter)"]
    OPS["Dashboard<br/>(navegador)"]
  end

  CF["CloudFront + S3<br/>dashboard estático"]
  WAF["AWS WAF"]
  ALB["Application Load Balancer"]

  subgraph VPC["VPC (3 zonas de disponibilidad)"]
    subgraph Private["Subredes privadas"]
      ING["ECS Fargate<br/>ingestion (autoescala por CPU/peticiones)"]
      PROC["ECS Fargate<br/>processor (autoescala por lag de Kafka, máx. = particiones)"]
      API["ECS Fargate<br/>fleet-api (SSE)"]
      AG["ECS Fargate<br/>agent"]
      MSK[("Amazon MSK<br/>Kafka")]
      DB[("EC2 + EBS gp3<br/>PostgreSQL + TimescaleDB + PostGIS<br/>primario + réplica")]
    end
  end

  SM["Secrets Manager"]
  CW["CloudWatch / Managed Prometheus + Grafana"]
  LLM[["Proveedor LLM<br/>(salida por NAT)"]]

  MOB --> WAF --> ALB
  OPS --> CF
  CF -->|"/v1/*"| WAF
  ALB --> ING & API & AG
  ING --> MSK
  MSK --> PROC
  PROC --> DB
  PROC --> MSK
  MSK --> API
  API --> DB
  AG -->|"circuit breaker"| API
  AG -->|"circuit breaker"| LLM
  ING & PROC & API & AG -.-> SM
  ING & PROC & API & AG -.-> CW
```

## Correspondencia local → nube

| Componente | Local (Docker Compose) | AWS | Decisión clave |
|---|---|---|---|
| Kafka | 1 broker KRaft | **Amazon MSK** (3 brokers, 3 AZ) | Mismo protocolo: el código no cambia (ADR-003) |
| Base de datos | Contenedor TimescaleDB + PostGIS | **EC2 + EBS** autoadministrado, o **Timescale Cloud** | RDS no ofrece TimescaleDB (ADR-004). Respaldos con `pgBackRest` a S3 |
| ingestion, processor, fleet-api, agent | 4 contenedores de la misma imagen | **ECS Fargate**: 4 servicios, misma imagen en ECR | Sin servidores que administrar |
| Dashboard | Contenedor nginx (SPA + proxy de `/v1/*`) | **S3 + CloudFront** | Sitio estático; CloudFront reenvía `/v1/*` al ALB: un solo dominio, mismo origen y sin CORS (ADR-009, ADR-017) |
| Secretos | `.env` | **Secrets Manager** | Clave del LLM y credenciales de la base de datos |
| Observabilidad | Perfil opcional Prometheus + Grafana | CloudWatch Logs + Managed Prometheus + Managed Grafana | OpenTelemetry como estándar (sin lock-in) |
| Entrada | Puertos locales | ALB + WAF (rate limiting) | SSE requiere un *idle timeout* del ALB mayor que el *heartbeat* |

## Escalado

| Servicio | Métrica de escalado | Límite |
|---|---|---|
| ingestion | CPU y peticiones por destino | Sin estado: escala libremente |
| processor | **Lag del grupo de consumidores** | Máximo = número de particiones (12) |
| fleet-api | Conexiones SSE activas | Cada instancia consume todos los eventos (grupo de consumidores propio por instancia) |
| agent | Peticiones concurrentes | Limitado por los límites de tasa del LLM |

## Seguridad

- Todo en subredes privadas excepto ALB y CloudFront.
- Security groups mínimos: solo el ALB habla con los servicios; solo los servicios hablan con MSK y la base de datos.
- Cifrado en tránsito (TLS en MSK y en la base de datos) y en reposo (EBS, S3, MSK con KMS).
- Roles IAM por servicio con mínimo privilegio.

## IaC implementada (`infra/terraform/`)

| Incluido en el Terraform mínimo | Solo documentado |
|---|---|
| VPC, subredes, NAT, flow logs | S3 + CloudFront para el dashboard |
| KMS, logs cifrados, Secrets Manager | WAF y access logs del ALB |
| MSK (TLS + IAM) | Autoescalado de servicios |
| EC2 + EBS con TimescaleDB/PostGIS | Managed Prometheus/Grafana |
| ECR, ALB (HTTPS), ECS Fargate (4 servicios), Service Connect | Réplica de la base de datos y pgBackRest |

Validación en CI: `terraform fmt -check`, `terraform validate`, `tflint`, `checkov` (`.github/workflows/infra-ci.yml`). Detalles y diferencias local/nube en `infra/terraform/README.md`.

## Costos

Estimar con AWS Pricing Calculator antes de desplegar. Los componentes de mayor costo esperado son MSK (brokers siempre encendidos) y la instancia de base de datos. Para un entorno `dev`, considerar MSK con brokers pequeños o un Kafka autoadministrado en una sola instancia.
