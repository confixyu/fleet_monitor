variable "project" {
  description = "Nombre del proyecto (prefijo de todos los recursos)."
  type        = string
  default     = "fleet-monitor"
}

variable "environment" {
  description = "Entorno: dev o prod."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "environment debe ser dev o prod."
  }
}

variable "aws_region" {
  description = "Región de AWS."
  type        = string
  default     = "us-east-1"
}

variable "availability_zones" {
  description = "Zonas de disponibilidad fijas (deben pertenecer a aws_region). MSK usa un broker por zona."
  type        = list(string)
  default     = ["us-east-1a", "us-east-1b"]

  validation {
    condition     = length(var.availability_zones) >= 2
    error_message = "Se necesitan al menos 2 zonas de disponibilidad."
  }
}

variable "vpc_cidr" {
  description = "Rango CIDR de la VPC."
  type        = string
  default     = "10.20.0.0/16"
}

variable "certificate_arn" {
  description = "ARN del certificado ACM para el listener HTTPS del ALB."
  type        = string
}

variable "image_tag" {
  description = "Tag inmutable de la imagen del backend en ECR (por ejemplo, el SHA del commit)."
  type        = string
}

variable "kafka_version" {
  description = "Versión de Kafka en MSK. Verificar las versiones soportadas por MSK antes de aplicar."
  type        = string
  default     = "3.8.x"
}

variable "msk_instance_type" {
  description = "Tipo de instancia de los brokers de MSK."
  type        = string
  default     = "kafka.t3.small"
}

variable "db_instance_type" {
  description = "Tipo de instancia EC2 para PostgreSQL + TimescaleDB + PostGIS."
  type        = string
  default     = "r6i.large"
}

variable "db_volume_gb" {
  description = "Tamaño del volumen de datos de la base de datos (GB). Ver cálculo en ADR-004."
  type        = number
  default     = 200
}

variable "db_image" {
  description = "Imagen de TimescaleDB con PostGIS. Verificar el tag antes de aplicar."
  type        = string
  default     = "timescale/timescaledb-ha:pg17"
}

variable "llm_provider" {
  description = "Proveedor del LLM: openai o anthropic (ADR-008, ADR-019)."
  type        = string
  default     = "openai"
}

variable "llm_model" {
  description = "ID del modelo del LLM (ADR-008, ADR-019). Tomar el ID vigente de la documentación del proveedor."
  type        = string
  default     = ""
}

variable "llm_fallback_provider" {
  description = "Proveedor del LLM de fallback (ADR-008). Vacío = sin fallback: no se crea su secreto ni se inyecta su clave."
  type        = string
  default     = ""
}

variable "llm_fallback_model" {
  description = "ID del modelo de fallback (ADR-008). Obligatorio si llm_fallback_provider no está vacío."
  type        = string
  default     = ""
}

variable "log_retention_days" {
  description = "Días de retención de logs en CloudWatch."
  type        = number
  default     = 30
}
