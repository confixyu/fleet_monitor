# ADR-015: Ejecución local con Docker Compose + Terraform mínimo validado en CI (sin desplegar)

- **Estado:** Aceptado (reemplaza la versión "solo documentación")
- **Fecha:** 2026-12-05
- **Relacionado con:** ADR-003 (Kafka), ADR-004 (TimescaleDB), ADR-008 (independencia del proveedor)

## Contexto

Los requisitos piden ejecución local con Docker Compose **y** scripts de IaC (Terraform o AWS CDK). Desplegar en la nube cuesta dinero y tiempo, pero entregar la nube solo como documentación dejaría incumplido un requisito explícito.

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| Solo local + nube documentada | Lo más simple | No entrega scripts de IaC (requisito explícito) |
| **Local + Terraform mínimo validado en CI, sin `apply`** | Cumple el requisito con código verificable; el análisis estático audita lo que genera la IA | No se prueba un despliegue real |
| Despliegue real en AWS | Demostración completa | Costo, tiempo y riesgo de no terminar |

Terraform frente a CDK: Terraform es multi-nube (coherente con "no depender del proveedor") y tiene mejores validadores estáticos (`tflint`, `checkov`).

## Decisión

- **Ejecución del MVP:** solo local, `make up` (Docker Compose).
- **IaC:** `infra/terraform/` para AWS: VPC, KMS, MSK (TLS + IAM), EC2 + EBS con TimescaleDB/PostGIS (RDS no ofrece la extensión, ADR-004), ECR, ALB, ECS Fargate con los 4 servicios y Service Connect, Secrets Manager.
- **Verificación:** `.github/workflows/infra-ci.yml` ejecuta `terraform fmt -check`, `terraform validate`, `tflint` y `checkov` en cada cambio. **No se ejecuta `apply`.**
- **Estado al crear este ADR:** `checkov` con 223 controles aprobados, 0 fallos y 16 omisiones justificadas en el código. `fmt`, `validate` y `tflint` quedan para la primera ejecución de CI (no se pudieron correr en el entorno donde se generó).

## Consecuencias

- ✅ Cumple el requisito con código que se puede auditar y que la CI verifica.
- ✅ `checkov` actúa como revisor automático de la IaC generada por IA (ver AUD-002).
- ✅ Diseño coherente con los ADRs: MSK habla el mismo protocolo que el Kafka local; la base de datos sigue siendo PostgreSQL + TimescaleDB + PostGIS.
- ⚠️ Sin `apply` no se prueba el despliegue real: se declara de forma explícita en el README.
- ⚠️ Diferencias local/nube que el código debe soportar por configuración: seguridad de Kafka (`PLAINTEXT` frente a `SASL_SSL` + IAM) y origen de los secretos.
- 📝 Mejoras documentadas para producción: un rol IAM por servicio, WAF, access logs del ALB, 3 brokers con RF=3, NAT por zona, rotación de secretos y respaldos con pgBackRest.
