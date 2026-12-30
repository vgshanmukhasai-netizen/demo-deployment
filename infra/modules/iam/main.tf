###############################################################################
# IAM roles for the ECS task
#  * execution role - pull image from ECR, write logs, read MongoDB secret
#  * task role      - least privilege for the app: read/write knowledge & S3
#                     cloud backups, invoke configured Bedrock models
###############################################################################
data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}

data "aws_iam_policy_document" "ecs_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

# ------------------------------------------------------------- execution role
resource "aws_iam_role" "execution" {
  name               = "${var.name}-ecs-execution"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
}

resource "aws_iam_role_policy_attachment" "execution" {
  role       = aws_iam_role.execution.name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

data "aws_iam_policy_document" "execution_secrets" {
  count = var.mongodb_secret_arn == "" ? 0 : 1
  statement {
    sid       = "ReadMongoDBSecret"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [var.mongodb_secret_arn]
  }
}

resource "aws_iam_role_policy" "execution_secrets" {
  count  = var.mongodb_secret_arn == "" ? 0 : 1
  name   = "${var.name}-exec-secrets"
  role   = aws_iam_role.execution.id
  policy = data.aws_iam_policy_document.execution_secrets[0].json
}

# ------------------------------------------------------------------ task role
resource "aws_iam_role" "task" {
  name               = "${var.name}-ecs-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
}

locals {
  p = data.aws_partition.current.partition
  bedrock_resources = flatten([
    for id in var.bedrock_model_ids : [
      "arn:${local.p}:bedrock:*::foundation-model/${replace(id, "/^(us|eu|apac|global)\\./", "")}",
      "arn:${local.p}:bedrock:*:${data.aws_caller_identity.current.account_id}:inference-profile/${id}",
    ]
  ])
}

data "aws_iam_policy_document" "task" {
  statement {
    sid       = "ListKnowledgeBucket"
    actions   = ["s3:ListBucket", "s3:GetBucketVersioning"]
    resources = [var.knowledge_bucket_arn]
  }

  statement {
    sid       = "ReadKnowledgeAndBackups"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${var.knowledge_bucket_arn}/*"]
  }

  statement {
    sid     = "WriteIndexesTenantsAndZeroLossBackups"
    actions = ["s3:PutObject"]
    resources = [
      "${var.knowledge_bucket_arn}/${var.knowledge_prefix}/index/*",
      "${var.knowledge_bucket_arn}/tenants/*",
      "${var.knowledge_bucket_arn}/backups/*",
    ]
  }

  dynamic "statement" {
    for_each = length(var.bedrock_model_ids) > 0 ? [1] : []
    content {
      sid       = "InvokeBedrockModels"
      actions   = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
      resources = local.bedrock_resources
    }
  }
}

resource "aws_iam_role_policy" "task" {
  name   = "${var.name}-task-policy"
  role   = aws_iam_role.task.id
  policy = data.aws_iam_policy_document.task.json
}

variable "name" {
  type = string
}

variable "knowledge_bucket_arn" {
  type = string
}

variable "knowledge_prefix" {
  type    = string
  default = "knowledge"
}

variable "mongodb_secret_arn" {
  description = "Secrets Manager ARN storing MONGODB_URI for ECS secret injection."
  type        = string
  default     = ""
}

variable "bedrock_model_ids" {
  description = "Bedrock model ids the task may invoke (LLM + embeddings)."
  type        = list(string)
  default     = []
}

output "execution_role_arn" {
  value = aws_iam_role.execution.arn
}

output "task_role_arn" {
  value = aws_iam_role.task.arn
}

output "task_role_name" {
  value = aws_iam_role.task.name
}
