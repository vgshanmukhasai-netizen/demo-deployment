###############################################################################
# One-time remote state bootstrap: S3 bucket + DynamoDB state-lock table.
# Run once per AWS account before `terraform init` in `infra/`:
#   cd infra/bootstrap && terraform init && terraform apply
###############################################################################
terraform {
  required_version = ">= 1.5.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
  }
}

provider "aws" {
  region = var.aws_region
}

data "aws_caller_identity" "current" {}

locals {
  bucket_name = "${var.project}-tfstate-${data.aws_caller_identity.current.account_id}-${var.aws_region}"
  lock_table  = "${var.project}-tf-locks"
}

resource "aws_s3_bucket" "tfstate" {
  bucket = local.bucket_name
  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_versioning" "tfstate" {
  bucket = aws_s3_bucket.tfstate.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "tfstate" {
  bucket = aws_s3_bucket.tfstate.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "tfstate" {
  bucket                  = aws_s3_bucket.tfstate.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_dynamodb_table" "locks" {
  name         = local.lock_table
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "LockID"

  attribute {
    name = "LockID"
    type = "S"
  }
}

variable "project" {
  type    = string
  default = "campus-ai"
}

variable "aws_region" {
  type    = string
  default = "ap-south-1"
}

output "state_bucket" {
  value = aws_s3_bucket.tfstate.id
}

output "dynamodb_lock_table" {
  value = aws_dynamodb_table.locks.name
}
