###############################################################################
# Managed MongoDB-Compatible Cloud Database on AWS (Amazon DocumentDB 5.0)
#  * Encrypted at rest via customer-managed KMS key (auto-rotated)
#  * TLS in transit enforced via parameter group
#  * Automated daily backups + point-in-time recovery (up to 35 days)
#  * Final snapshot + deletion protection in production (zero data loss)
#  * Credentials & full MONGODB_URI stored in AWS Secrets Manager
#  * Also supports an external MongoDB Atlas URI if supplied
###############################################################################
resource "random_password" "master" {
  count            = var.external_mongodb_uri == "" ? 1 : 0
  length           = 28
  special          = false # URL-safe characters for clean MongoDB connection URI
  min_upper        = 3
  min_lower        = 3
  min_numeric      = 3
}

resource "aws_kms_key" "docdb" {
  count                   = var.external_mongodb_uri == "" ? 1 : 0
  description             = "${var.name} DocumentDB (MongoDB) encryption key"
  deletion_window_in_days = 14
  enable_key_rotation     = true
}

resource "aws_kms_alias" "docdb" {
  count         = var.external_mongodb_uri == "" ? 1 : 0
  name          = "alias/${var.name}-docdb"
  target_key_id = aws_kms_key.docdb[0].key_id
}

resource "aws_security_group" "docdb" {
  count       = var.external_mongodb_uri == "" ? 1 : 0
  name        = "${var.name}-docdb-sg"
  description = "Allow MongoDB (27017) strictly from Campus AI ECS tasks"
  vpc_id      = var.vpc_id
  tags        = { Name = "${var.name}-docdb-sg" }
}

resource "aws_vpc_security_group_ingress_rule" "from_ecs_tasks" {
  count                        = var.external_mongodb_uri == "" ? 1 : 0
  security_group_id            = aws_security_group.docdb[0].id
  referenced_security_group_id = var.task_security_group_id
  from_port                    = 27017
  to_port                      = 27017
  ip_protocol                  = "tcp"
}

resource "aws_docdb_subnet_group" "this" {
  count      = var.external_mongodb_uri == "" ? 1 : 0
  name       = "${var.name}-docdb-subnets"
  subnet_ids = var.subnet_ids
  tags       = { Name = "${var.name}-docdb-subnets" }
}

resource "aws_docdb_cluster_parameter_group" "this" {
  count       = var.external_mongodb_uri == "" ? 1 : 0
  family      = "docdb5.0"
  name        = "${var.name}-docdb-params"
  description = "Enforce TLS and audit logging for Campus AI MongoDB cluster"

  parameter {
    name  = "tls"
    value = "enabled"
  }

  parameter {
    name  = "audit_logs"
    value = "enabled"
  }
}

resource "aws_docdb_cluster" "this" {
  count                           = var.external_mongodb_uri == "" ? 1 : 0
  cluster_identifier              = "${var.name}-mongodb"
  engine                          = "docdb"
  engine_version                  = "5.0.0"
  master_username                 = var.master_username
  master_password                 = random_password.master[0].result
  db_subnet_group_name            = aws_docdb_subnet_group.this[0].name
  db_cluster_parameter_group_name = aws_docdb_cluster_parameter_group.this[0].name
  vpc_security_group_ids          = [aws_security_group.docdb[0].id]
  port                            = 27017

  # Zero-data-loss durability & encryption settings
  storage_encrypted               = true
  kms_key_id                      = aws_kms_key.docdb[0].arn
  backup_retention_period         = var.backup_retention_days
  preferred_backup_window         = "20:00-21:00"
  preferred_maintenance_window    = "sun:21:30-sun:22:30"
  deletion_protection             = var.deletion_protection
  skip_final_snapshot             = !var.deletion_protection
  final_snapshot_identifier       = var.deletion_protection ? "${var.name}-final-snapshot" : null
  enabled_cloudwatch_logs_exports = ["audit", "profiler"]
}

resource "aws_docdb_cluster_instance" "this" {
  count              = var.external_mongodb_uri == "" ? var.instance_count : 0
  identifier         = "${var.name}-mongodb-${count.index}"
  cluster_identifier = aws_docdb_cluster.this[0].id
  instance_class     = var.instance_class
  apply_immediately  = true
}

locals {
  generated_uri = var.external_mongodb_uri != "" ? var.external_mongodb_uri : (
    "mongodb://${var.master_username}:${random_password.master[0].result}@${aws_docdb_cluster.this[0].endpoint}:27017/${var.database_name}?tls=true&tlsCAFile=/etc/ssl/certs/global-bundle.pem&replicaSet=rs0&readPreference=secondaryPreferred&retryWrites=false"
  )
}

resource "aws_secretsmanager_secret" "mongodb_uri" {
  name                    = "${var.name}/mongodb-uri"
  description             = "MongoDB / DocumentDB connection URI for Campus AI"
  recovery_window_in_days = var.deletion_protection ? 30 : 0
}

resource "aws_secretsmanager_secret_version" "mongodb_uri" {
  secret_id     = aws_secretsmanager_secret.mongodb_uri.id
  secret_string = local.generated_uri
}

variable "name" {
  type = string
}

variable "vpc_id" {
  type = string
}

variable "subnet_ids" {
  type = list(string)
}

variable "task_security_group_id" {
  type = string
}

variable "master_username" {
  type    = string
  default = "campusadmin"
}

variable "database_name" {
  type    = string
  default = "campus_ai"
}

variable "instance_class" {
  description = "DocumentDB instance size (db.t3.medium for dev, db.r6g.large for prod)."
  type        = string
  default     = "db.t3.medium"
}

variable "instance_count" {
  description = "1 for dev, 2+ across AZs for zero-downtime Multi-AZ failover in prod."
  type        = number
  default     = 1
}

variable "backup_retention_days" {
  type    = number
  default = 7
}

variable "deletion_protection" {
  type    = bool
  default = true
}

variable "external_mongodb_uri" {
  description = "Optional external MongoDB Atlas URI. When set, skips creating DocumentDB and stores this URI in Secrets Manager."
  type        = string
  default     = ""
  sensitive   = true
}

output "mongodb_secret_arn" {
  value = aws_secretsmanager_secret.mongodb_uri.arn
}

output "cluster_identifier" {
  value = var.external_mongodb_uri == "" ? aws_docdb_cluster.this[0].cluster_identifier : "external-mongodb-atlas"
}

output "endpoint" {
  value = var.external_mongodb_uri == "" ? aws_docdb_cluster.this[0].endpoint : "external-atlas-cluster"
}
