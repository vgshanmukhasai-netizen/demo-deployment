###############################################################################
# Persistent Shared Storage on AWS EFS (Zero Data Loss across ECS Task Scaling)
#  * Encrypted at rest + AWS Backup automatic daily snapshots enabled
#  * Mounted at /srv/artifacts in every ECS Fargate task (UID/GID 10001)
###############################################################################
resource "aws_security_group" "efs" {
  name        = "${var.name}-efs-sg"
  description = "Allow NFS (2049) strictly from Campus AI ECS tasks"
  vpc_id      = var.vpc_id
  tags        = { Name = "${var.name}-efs-sg" }
}

resource "aws_vpc_security_group_ingress_rule" "nfs_from_ecs" {
  security_group_id            = aws_security_group.efs.id
  referenced_security_group_id = var.task_security_group_id
  from_port                    = 2049
  to_port                      = 2049
  ip_protocol                  = "tcp"
}

resource "aws_efs_file_system" "this" {
  creation_token   = "${var.name}-artifacts"
  encrypted        = true
  performance_mode = "generalPurpose"
  throughput_mode  = "bursting"

  lifecycle_policy {
    transition_to_ia = "AFTER_30_DAYS"
  }

  tags = { Name = "${var.name}-efs" }
}

resource "aws_efs_backup_policy" "this" {
  file_system_id = aws_efs_file_system.this.id
  backup_policy {
    status = "ENABLED"
  }
}

resource "aws_efs_mount_target" "this" {
  count           = length(var.subnet_ids)
  file_system_id  = aws_efs_file_system.this.id
  subnet_id       = var.subnet_ids[count.index]
  security_groups = [aws_security_group.efs.id]
}

resource "aws_efs_access_point" "artifacts" {
  file_system_id = aws_efs_file_system.this.id

  posix_user {
    uid = 10001
    gid = 10001
  }

  root_directory {
    path = "/campus-ai-artifacts"
    creation_info {
      owner_uid   = 10001
      owner_gid   = 10001
      permissions = "0750"
    }
  }

  tags = { Name = "${var.name}-artifacts-ap" }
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

output "file_system_id" {
  value = aws_efs_file_system.this.id
}

output "access_point_id" {
  value = aws_efs_access_point.artifacts.id
}
