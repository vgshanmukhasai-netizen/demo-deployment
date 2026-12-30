###############################################################################
# Knowledge-base bucket: versioned, encrypted, private. The verified campus
# CSVs are uploaded by Terraform so the documents are versioned with the infra.
###############################################################################
data "aws_caller_identity" "current" {}

resource "aws_s3_bucket" "knowledge" {
  bucket        = "${var.name}-knowledge-${data.aws_caller_identity.current.account_id}"
  force_destroy = var.force_destroy
}

resource "aws_s3_bucket_ownership_controls" "knowledge" {
  bucket = aws_s3_bucket.knowledge.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "knowledge" {
  bucket                  = aws_s3_bucket.knowledge.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "knowledge" {
  bucket = aws_s3_bucket.knowledge.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "knowledge" {
  bucket = aws_s3_bucket.knowledge.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "knowledge" {
  bucket = aws_s3_bucket.knowledge.id
  rule {
    id     = "expire-old-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 30
    }
  }
}

resource "aws_s3_bucket_policy" "tls_only" {
  bucket = aws_s3_bucket.knowledge.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.knowledge.arn, "${aws_s3_bucket.knowledge.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.knowledge]
}

resource "aws_s3_object" "documents" {
  for_each = var.data_dir == "" ? toset([]) : fileset(var.data_dir, "*.{csv,md}")

  bucket       = aws_s3_bucket.knowledge.id
  key          = "${var.prefix}/data/${each.value}"
  source       = "${var.data_dir}/${each.value}"
  etag         = filemd5("${var.data_dir}/${each.value}")
  content_type = endswith(each.value, ".csv") ? "text/csv" : "text/markdown"
}

variable "name" {
  type = string
}

variable "prefix" {
  description = "Key prefix for the knowledge base (data/ and index/ live under it)."
  type        = string
  default     = "knowledge"
}

variable "data_dir" {
  description = "Local directory with the campus CSV datasets to upload. Empty string skips the upload."
  type        = string
  default     = ""
}

variable "force_destroy" {
  type    = bool
  default = false
}

output "bucket_name" {
  value = aws_s3_bucket.knowledge.id
}

output "bucket_arn" {
  value = aws_s3_bucket.knowledge.arn
}

output "knowledge_uri" {
  value = "s3://${aws_s3_bucket.knowledge.id}/${var.prefix}"
}

output "document_count" {
  value = length(aws_s3_object.documents)
}
