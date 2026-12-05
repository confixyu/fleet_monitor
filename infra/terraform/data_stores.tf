# ---------------------------------------------------------------------------
# Kafka: Amazon MSK (ADR-003). Mismo protocolo que en local; autenticación IAM.
# ---------------------------------------------------------------------------
resource "aws_msk_configuration" "main" {
  name           = "${local.name}-kafka-config"
  kafka_versions = [var.kafka_version]

  # dev: 2 brokers, RF=2. prod: 3 brokers (3 AZ), RF=3, min.insync.replicas=2.
  server_properties = <<-PROPERTIES
    auto.create.topics.enable=false
    default.replication.factor=2
    min.insync.replicas=1
    num.partitions=12
  PROPERTIES
}

resource "aws_msk_cluster" "main" {
  cluster_name           = "${local.name}-kafka"
  kafka_version          = var.kafka_version
  number_of_broker_nodes = length(local.azs)

  broker_node_group_info {
    instance_type   = var.msk_instance_type
    client_subnets  = aws_subnet.private[*].id
    security_groups = [aws_security_group.msk.id]

    storage_info {
      ebs_storage_info {
        volume_size = 50
      }
    }
  }

  encryption_info {
    encryption_at_rest_kms_key_arn = aws_kms_key.main.arn

    encryption_in_transit {
      client_broker = "TLS"
      in_cluster    = true
    }
  }

  client_authentication {
    sasl {
      iam = true
    }
  }

  configuration_info {
    arn      = aws_msk_configuration.main.arn
    revision = aws_msk_configuration.main.latest_revision
  }

  logging_info {
    broker_logs {
      cloudwatch_logs {
        enabled   = true
        log_group = aws_cloudwatch_log_group.msk.name
      }
    }
  }
}

# ---------------------------------------------------------------------------
# Base de datos: EC2 + EBS con TimescaleDB + PostGIS (ADR-004: RDS no ofrece TimescaleDB)
# ---------------------------------------------------------------------------
data "aws_ssm_parameter" "al2023_ami" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

resource "random_password" "db" {
  length  = 32
  special = false
}

resource "aws_secretsmanager_secret" "db_password" {
  #checkov:skip=CKV2_AWS_57:La rotación automática requiere una Lambda de rotación; fuera del alcance del MVP

  name                    = "${local.name}/db-password"
  kms_key_id              = aws_kms_key.main.arn
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret_version" "db_password" {
  secret_id     = aws_secretsmanager_secret.db_password.id
  secret_string = random_password.db.result
}

# El valor se carga fuera de Terraform (aws secretsmanager put-secret-value) para que
# la clave del proveedor LLM nunca quede en el estado de Terraform.
resource "aws_secretsmanager_secret" "llm_api_key" {
  #checkov:skip=CKV2_AWS_57:Clave de un proveedor externo; la rotación es manual en la consola del proveedor

  name                    = "${local.name}/llm-api-key"
  kms_key_id              = aws_kms_key.main.arn
  recovery_window_in_days = 7
}

# Clave del proveedor LLM de fallback (ADR-008). Solo existe si hay fallback configurado;
# como la principal, el valor se carga fuera de Terraform y nunca queda en el estado.
resource "aws_secretsmanager_secret" "llm_fallback_api_key" {
  #checkov:skip=CKV2_AWS_57:Clave de un proveedor externo; la rotación es manual en la consola del proveedor
  count = local.llm_fallback_enabled ? 1 : 0

  name                    = "${local.name}/llm-fallback-api-key"
  kms_key_id              = aws_kms_key.main.arn
  recovery_window_in_days = 7
}

resource "aws_instance" "db" {
  ami                    = data.aws_ssm_parameter.al2023_ami.value
  instance_type          = var.db_instance_type
  subnet_id              = aws_subnet.private[0].id
  vpc_security_group_ids = [aws_security_group.db.id]
  iam_instance_profile   = aws_iam_instance_profile.db.name
  monitoring             = true
  ebs_optimized          = true

  user_data = templatefile("${path.module}/templates/db-user-data.sh.tftpl", {
    region     = var.aws_region
    secret_arn = aws_secretsmanager_secret.db_password.arn
    db_name    = local.db_name
    db_user    = local.db_user
    image      = var.db_image
  })

  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required"
  }

  root_block_device {
    encrypted   = true
    kms_key_id  = aws_kms_key.main.arn
    volume_type = "gp3"
    volume_size = 20
  }

  tags = { Name = "${local.name}-timescaledb" }
}

resource "aws_ebs_volume" "db_data" {
  #checkov:skip=CKV2_AWS_9:Respaldos con pgBackRest hacia S3 (documentado en cloud.md); sin AWS Backup en el MVP

  availability_zone = local.azs[0]
  size              = var.db_volume_gb
  type              = "gp3"
  encrypted         = true
  kms_key_id        = aws_kms_key.main.arn

  tags = { Name = "${local.name}-timescaledb-data" }
}

resource "aws_volume_attachment" "db_data" {
  device_name = "/dev/sdf"
  volume_id   = aws_ebs_volume.db_data.id
  instance_id = aws_instance.db.id
}
