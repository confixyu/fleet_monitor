output "alb_dns_name" {
  description = "DNS público del load balancer (apuntar el dominio del certificado aquí)."
  value       = aws_lb.main.dns_name
}

output "ecr_backend_url" {
  description = "Repositorio ECR donde publicar la imagen del backend."
  value       = aws_ecr_repository.backend.repository_url
}

output "msk_bootstrap_brokers_iam" {
  description = "Brokers de MSK con autenticación IAM."
  value       = aws_msk_cluster.main.bootstrap_brokers_sasl_iam
}

output "db_private_ip" {
  description = "IP privada de la instancia de TimescaleDB."
  value       = aws_instance.db.private_ip
}

output "llm_secret_name" {
  description = "Secreto donde cargar la clave del LLM (fuera de Terraform)."
  value       = aws_secretsmanager_secret.llm_api_key.name
}

output "llm_fallback_secret_name" {
  description = "Secreto donde cargar la clave del LLM de fallback (fuera de Terraform); null si no hay fallback."
  value       = try(aws_secretsmanager_secret.llm_fallback_api_key[0].name, null)
}
