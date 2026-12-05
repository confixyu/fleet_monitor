locals {
  name       = "${var.project}-${var.environment}"
  azs        = var.availability_zones
  account_id = data.aws_caller_identity.current.account_id
  db_name    = "fleet"
  db_user    = "fleet"

  # Fallback del LLM (ADR-008): activo solo si se configura un proveedor alternativo.
  llm_fallback_enabled = var.llm_fallback_provider != ""

  # Un solo proyecto Python, cuatro procesos (MVP). Misma imagen, distinto comando.
  # db / llm: qué secretos recibe cada contenedor (solo los que necesita, ADR-017).
  # ingestion no tiene acceso a la base de datos: solo publica en Kafka.
  services = {
    ingestion = {
      command       = ["python", "-m", "fleet.ingestion"]
      port          = 8000
      cpu           = 512
      memory        = 1024
      desired_count = 2
      path_patterns = ["/v1/telemetry/*"]
      priority      = 10
      llm           = false
      db            = false
    }
    processor = {
      command       = ["python", "-m", "fleet.processor"]
      port          = null
      cpu           = 1024
      memory        = 2048
      desired_count = 2
      path_patterns = []
      priority      = 0
      llm           = false
      db            = true
    }
    fleet_api = {
      command       = ["python", "-m", "fleet.fleet_api"]
      port          = 8000
      cpu           = 512
      memory        = 1024
      desired_count = 2
      path_patterns = []
      priority      = 0
      llm           = false
      db            = true
    }
    agent = {
      command       = ["python", "-m", "fleet.agent"]
      port          = 8000
      cpu           = 512
      memory        = 1024
      desired_count = 1
      path_patterns = ["/v1/chat*"]
      priority      = 20
      llm           = true
      db            = true
    }
  }

  http_services = { for k, v in local.services : k => v if v.port != null }
  routed        = { for k, v in local.http_services : k => v if length(v.path_patterns) > 0 }
}
