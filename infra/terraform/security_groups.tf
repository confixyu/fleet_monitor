resource "aws_security_group" "alb" {
  #checkov:skip=CKV_AWS_260:El puerto 80 solo redirige a HTTPS (listener http_redirect)
  name        = "${local.name}-alb"
  description = "ALB publico: HTTPS desde internet"
  vpc_id      = aws_vpc.main.id

  ingress {
    description = "HTTPS desde internet"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  ingress {
    description = "HTTP desde internet, solo para redirigir a HTTPS"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    description = "Hacia las tareas de ECS dentro de la VPC"
    from_port   = 8000
    to_port     = 8000
    protocol    = "tcp"
    cidr_blocks = [var.vpc_cidr]
  }
}

resource "aws_security_group" "tasks" {
  name        = "${local.name}-tasks"
  description = "Tareas ECS: solo reciben trafico del ALB y de otras tareas"
  vpc_id      = aws_vpc.main.id

  ingress {
    description     = "HTTP desde el ALB"
    from_port       = 8000
    to_port         = 8000
    protocol        = "tcp"
    security_groups = [aws_security_group.alb.id]
  }

  ingress {
    description = "Service Connect entre tareas (agent hacia fleet-api)"
    from_port   = 8000
    to_port     = 8000
    protocol    = "tcp"
    self        = true
  }

  egress {
    description = "HTTPS saliente: ECR, Secrets Manager, CloudWatch y proveedor LLM (via NAT)"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    description = "Service Connect entre tareas"
    from_port   = 8000
    to_port     = 8000
    protocol    = "tcp"
    self        = true
  }

  egress {
    description = "PostgreSQL dentro de la VPC"
    from_port   = 5432
    to_port     = 5432
    protocol    = "tcp"
    cidr_blocks = [var.vpc_cidr]
  }

  egress {
    description = "Kafka (MSK con autenticacion IAM) dentro de la VPC"
    from_port   = 9098
    to_port     = 9098
    protocol    = "tcp"
    cidr_blocks = [var.vpc_cidr]
  }
}

resource "aws_security_group" "db" {
  name        = "${local.name}-db"
  description = "PostgreSQL TimescaleDB: solo desde las tareas ECS"
  vpc_id      = aws_vpc.main.id

  ingress {
    description     = "PostgreSQL desde las tareas ECS"
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.tasks.id]
  }

  egress {
    description = "HTTPS saliente: paquetes, imagen de Docker y Secrets Manager (via NAT)"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group" "msk" {
  name        = "${local.name}-msk"
  description = "MSK: solo desde las tareas ECS con autenticacion IAM"
  vpc_id      = aws_vpc.main.id

  ingress {
    description     = "Kafka SASL IAM desde las tareas ECS"
    from_port       = 9098
    to_port         = 9098
    protocol        = "tcp"
    security_groups = [aws_security_group.tasks.id]
  }
}
