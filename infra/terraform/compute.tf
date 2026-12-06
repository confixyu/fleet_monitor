# ---------------------------------------------------------------------------
# Imagen del backend
# ---------------------------------------------------------------------------
resource "aws_ecr_repository" "backend" {
  name                 = "${local.name}/backend"
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "KMS"
    kms_key         = aws_kms_key.main.arn
  }
}

resource "aws_ecr_lifecycle_policy" "backend" {
  repository = aws_ecr_repository.backend.name

  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Conservar las ultimas 20 imagenes"
      selection = {
        tagStatus   = "any"
        countType   = "imageCountMoreThan"
        countNumber = 20
      }
      action = { type = "expire" }
    }]
  })
}

# ---------------------------------------------------------------------------
# Load balancer: HTTPS público; HTTP solo redirige
# ---------------------------------------------------------------------------
resource "aws_lb" "main" {
  #checkov:skip=CKV_AWS_91:Los access logs requieren un bucket S3 dedicado; pendiente para prod
  #checkov:skip=CKV2_AWS_28:WAF documentado en cloud.md; fuera del alcance del MVP
  #checkov:skip=CKV_AWS_150:Protección contra borrado activa solo en prod (variable environment)

  name                       = "${local.name}-alb"
  load_balancer_type         = "application"
  internal                   = false
  security_groups            = [aws_security_group.alb.id]
  subnets                    = aws_subnet.public[*].id
  idle_timeout               = 300 # conexiones SSE de larga duración
  drop_invalid_header_fields = true
  enable_deletion_protection = var.environment == "prod"
}

resource "aws_lb_target_group" "svc" {
  #checkov:skip=CKV_AWS_378:TLS termina en el ALB; el tráfico ALB -> tareas viaja dentro de la VPC privada
  for_each = local.http_services

  name        = "${local.name}-${replace(each.key, "_", "-")}"
  port        = each.value.port
  protocol    = "HTTP"
  target_type = "ip"
  vpc_id      = aws_vpc.main.id

  health_check {
    path                = "/health"
    healthy_threshold   = 2
    unhealthy_threshold = 3
    interval            = 15
  }
}

resource "aws_lb_listener" "https" {
  load_balancer_arn = aws_lb.main.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.certificate_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.svc["fleet_api"].arn
  }
}

resource "aws_lb_listener" "http_redirect" {
  load_balancer_arn = aws_lb.main.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type = "redirect"

    redirect {
      port        = "443"
      protocol    = "HTTPS"
      status_code = "HTTP_301"
    }
  }
}

resource "aws_lb_listener_rule" "svc" {
  for_each = local.routed

  listener_arn = aws_lb_listener.https.arn
  priority     = each.value.priority

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.svc[each.key].arn
  }

  condition {
    path_pattern {
      values = each.value.path_patterns
    }
  }
}

# ---------------------------------------------------------------------------
# ECS Fargate: 4 servicios desde la misma imagen
# ---------------------------------------------------------------------------
resource "aws_ecs_cluster" "main" {
  name = "${local.name}-cluster"

  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

# Descubrimiento interno: el agente llama a fleet-api por http://fleet-api:8000
resource "aws_service_discovery_http_namespace" "main" {
  name = local.name
}

locals {
  common_env = [
    { name = "KAFKA_BOOTSTRAP_SERVERS", value = aws_msk_cluster.main.bootstrap_brokers_sasl_iam },
    { name = "KAFKA_SECURITY_PROTOCOL", value = "SASL_SSL" },
    { name = "KAFKA_SASL_MECHANISM", value = "OAUTHBEARER" },
    { name = "POSTGRES_HOST", value = aws_instance.db.private_ip },
    { name = "POSTGRES_DB", value = local.db_name },
    { name = "POSTGRES_USER", value = local.db_user },
    { name = "FLEET_API_URL", value = "http://fleet-api:8000" },
    { name = "LLM_PROVIDER", value = var.llm_provider },
    { name = "LLM_MODEL", value = var.llm_model },
    { name = "LLM_FALLBACK_PROVIDER", value = var.llm_fallback_provider },
    { name = "LLM_FALLBACK_MODEL", value = var.llm_fallback_model },
  ]

  db_secret = [{ name = "POSTGRES_PASSWORD", valueFrom = aws_secretsmanager_secret.db_password.arn }]
  # La clave de fallback solo se inyecta si existe su secreto: ECS no arranca la tarea si un secreto no tiene valor.
  llm_secret = concat(
    [{ name = "${upper(var.llm_provider)}_API_KEY", valueFrom = aws_secretsmanager_secret.llm_api_key.arn }],
    [for s in aws_secretsmanager_secret.llm_fallback_api_key : { name = "LLM_FALLBACK_API_KEY", valueFrom = s.arn }],
  )
}

resource "aws_ecs_task_definition" "svc" {
  for_each = local.services

  family                   = "${local.name}-${each.key}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = each.value.cpu
  memory                   = each.value.memory
  execution_role_arn       = aws_iam_role.ecs_execution.arn
  task_role_arn            = aws_iam_role.ecs_task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  # Sistema de archivos raíz de solo lectura; /tmp como volumen efímero
  volume {
    name = "tmp"
  }

  container_definitions = jsonencode([{
    name                   = each.key
    image                  = "${aws_ecr_repository.backend.repository_url}:${var.image_tag}"
    command                = each.value.command
    essential              = true
    readonlyRootFilesystem = true
    portMappings           = each.value.port == null ? [] : [{ name = "http", containerPort = each.value.port, protocol = "tcp" }]
    mountPoints            = [{ sourceVolume = "tmp", containerPath = "/tmp", readOnly = false }]
    environment            = local.common_env
    # Solo los secretos que necesita cada servicio: ingestion ninguno; el agente, base de datos + LLM.
    secrets = concat(each.value.db ? local.db_secret : [], each.value.llm ? local.llm_secret : [])

    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.svc[each.key].name
        "awslogs-region"        = var.aws_region
        "awslogs-stream-prefix" = each.key
      }
    }
  }])
}

resource "aws_ecs_service" "svc" {
  for_each = local.services

  name             = replace(each.key, "_", "-")
  cluster          = aws_ecs_cluster.main.id
  task_definition  = aws_ecs_task_definition.svc[each.key].arn
  desired_count    = each.value.desired_count
  launch_type      = "FARGATE"
  platform_version = "LATEST"

  network_configuration {
    subnets          = aws_subnet.private[*].id
    security_groups  = [aws_security_group.tasks.id]
    assign_public_ip = false
  }

  # "Circuit breaker" de despliegue: si las tareas nuevas no arrancan, ECS revierte solo
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  dynamic "load_balancer" {
    for_each = each.value.port == null ? [] : [each.value.port]

    content {
      target_group_arn = aws_lb_target_group.svc[each.key].arn
      container_name   = each.key
      container_port   = load_balancer.value
    }
  }

  service_connect_configuration {
    enabled   = true
    namespace = aws_service_discovery_http_namespace.main.arn

    dynamic "service" {
      for_each = each.key == "fleet_api" ? [1] : []

      content {
        port_name      = "http"
        discovery_name = "fleet-api"

        client_alias {
          port     = 8000
          dns_name = "fleet-api"
        }
      }
    }
  }

  depends_on = [aws_lb_listener.https]
}
