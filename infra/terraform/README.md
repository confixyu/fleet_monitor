# Terraform mínimo (AWS)

> **Alcance (ADR-015):** el código se **valida en CI** (`fmt`, `validate`, `tflint`, `checkov`) pero **no se despliega**. La ejecución real del MVP es local con Docker Compose (`make up`). El diseño completo está en `docs/03-architecture/cloud.md`.

## Qué crea

| Archivo | Recursos |
|---|---|
| `network.tf` | VPC, 2 subredes públicas y 2 privadas en zonas fijas, NAT, flow logs |
| `kms_logs.tf` | Llave KMS con rotación, grupos de logs cifrados |
| `security_groups.tf` | Grupos mínimos: ALB → tareas → (base de datos, MSK) |
| `data_stores.tf` | Amazon MSK (TLS + autenticación IAM), EC2 + EBS con TimescaleDB/PostGIS, secretos |
| `iam.tf` | Roles de ejecución y de tarea de ECS, rol de la instancia (SSM, sin SSH), flow logs |
| `compute.tf` | ECR, ALB (HTTPS, idle timeout para SSE), ECS Fargate con 4 servicios, Service Connect, circuit breaker de despliegue |

## Validar en local

```bash
cd infra/terraform
terraform fmt -check -recursive
terraform init -backend=false
terraform validate
tflint --init && tflint
checkov -d . --framework terraform --compact --quiet --skip-download
```

O desde la raíz: `make iac-check`.

## Controles de checkov omitidos (justificados en el código)

Cada omisión tiene su razón escrita junto al recurso (`#checkov:skip=...`). Resumen: retención de logs de 30 días en dev, rotación automática de secretos, access logs y WAF del ALB, protección contra borrado solo en prod, respaldo del EBS con pgBackRest, HTTP interno entre ALB y tareas, y el patrón estándar `"*"` en la política de la llave KMS.

## Diferencias con la ejecución local que el código debe soportar

- **Kafka:** en local es `PLAINTEXT`; en MSK es `SASL_SSL` con `OAUTHBEARER` (IAM). El adaptador de Kafka lee `KAFKA_SECURITY_PROTOCOL` y `KAFKA_SASL_MECHANISM` de la configuración y, en la nube, necesita el firmador de tokens IAM de MSK.
- **Secretos:** en local vienen de `.env`; en la nube, de Secrets Manager inyectados por ECS. La clave del LLM se carga fuera de Terraform para que no quede en el estado.

## Cómo se desplegaría (no ejecutado)

1. Crear el certificado en ACM y el bucket del estado remoto (descomentar el backend S3 en `versions.tf`).
2. Construir y publicar la imagen en ECR con un tag inmutable.
3. `terraform apply -var-file=dev.tfvars`.
4. Cargar la clave del LLM: `aws secretsmanager put-secret-value --secret-id <llm_secret_name> --secret-string ...`. Si se configuró `llm_fallback_provider`, cargar también la del fallback en `<llm_fallback_secret_name>`.
5. `terraform destroy` al terminar (MSK y NAT cobran por hora).
