data "aws_caller_identity" "current" {}

# Una sola llave KMS para el MVP: logs, secretos, MSK, EBS y ECR.
resource "aws_kms_key" "main" {
  description             = "CMK de ${local.name}: logs, secretos, MSK, EBS y ECR"
  deletion_window_in_days = 7
  enable_key_rotation     = true
  policy                  = data.aws_iam_policy_document.kms.json
}

resource "aws_kms_alias" "main" {
  name          = "alias/${local.name}"
  target_key_id = aws_kms_key.main.key_id
}

data "aws_iam_policy_document" "kms" {
  #checkov:skip=CKV_AWS_109:Política de llave KMS; "*" se refiere a la propia llave (patrón estándar de AWS)
  #checkov:skip=CKV_AWS_111:Política de llave KMS; "*" se refiere a la propia llave (patrón estándar de AWS)
  #checkov:skip=CKV_AWS_356:Política de llave KMS; "*" se refiere a la propia llave (patrón estándar de AWS)

  statement {
    sid       = "AccountAdministration"
    actions   = ["kms:*"]
    resources = ["*"]

    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${local.account_id}:root"]
    }
  }

  statement {
    sid       = "CloudWatchLogs"
    actions   = ["kms:Encrypt*", "kms:Decrypt*", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:Describe*"]
    resources = ["*"]

    principals {
      type        = "Service"
      identifiers = ["logs.${var.aws_region}.amazonaws.com"]
    }

    condition {
      test     = "ArnLike"
      variable = "kms:EncryptionContext:aws:logs:arn"
      values   = ["arn:aws:logs:${var.aws_region}:${local.account_id}:*"]
    }
  }
}

resource "aws_cloudwatch_log_group" "svc" {
  #checkov:skip=CKV_AWS_338:Retención de 30 días en dev por costo; se ajusta por variable en prod
  for_each = local.services

  name              = "/ecs/${local.name}/${each.key}"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.main.arn
}

resource "aws_cloudwatch_log_group" "msk" {
  #checkov:skip=CKV_AWS_338:Retención de 30 días en dev por costo; se ajusta por variable en prod
  name              = "/msk/${local.name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.main.arn
}

resource "aws_cloudwatch_log_group" "vpc_flow" {
  #checkov:skip=CKV_AWS_338:Retención de 30 días en dev por costo; se ajusta por variable en prod
  name              = "/vpc/${local.name}/flow-logs"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.main.arn
}
