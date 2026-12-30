variable "project" {
  description = "Short project slug used in resource names and tags."
  type        = string
  default     = "campus-ai"
}

variable "environment" {
  description = "Deployment environment (dev or prod)."
  type        = string

  validation {
    condition     = contains(["dev", "prod", "staging"], var.environment)
    error_message = "environment must be one of: dev, staging, prod."
  }
}

variable "aws_region" {
  description = "AWS region for VPC, ECS, ALB, S3, and CloudWatch."
  type        = string
  default     = "ap-south-1"
}

variable "repository" {
  description = "Git repository identifier for resource tagging."
  type        = string
  default     = "CampusAi-GenAi"
}

# ------------------------------------------------------------------ Networking
variable "vpc_cidr" {
  description = "CIDR block for the VPC."
  type        = string
  default     = "10.20.0.0/16"
}

variable "az_count" {
  description = "Number of availability zones."
  type        = number
  default     = 2
}

variable "enable_nat_gateway" {
  description = "Provision NAT Gateway(s) so ECS tasks run in private subnets."
  type        = bool
  default     = false
}

variable "single_nat_gateway" {
  description = "Use a single NAT Gateway shared across AZs to reduce cost."
  type        = bool
  default     = true
}

# --------------------------------------------------------------------- Compute
variable "image_tag" {
  description = "Docker image tag in ECR to deploy."
  type        = string
  default     = "latest"
}

variable "container_port" {
  description = "Port exposed by the FastAPI container."
  type        = number
  default     = 8000
}

variable "task_cpu" {
  description = "Fargate task vCPU units (256, 512, 1024, 2048)."
  type        = number
  default     = 512
}

variable "task_memory" {
  description = "Fargate task memory in MiB."
  type        = number
  default     = 1024
}

variable "min_tasks" {
  description = "Minimum (and initial desired) number of ECS tasks."
  type        = number
  default     = 1
}

variable "max_tasks" {
  description = "Maximum ECS tasks during admissions/exam traffic spikes."
  type        = number
  default     = 4
}

variable "use_fargate_spot" {
  description = "Run tasks on Fargate Spot (~70% cheaper for dev/non-critical workloads)."
  type        = bool
  default     = false
}

# --------------------------------------------------------------- AI & Storage
variable "llm_provider" {
  description = "Answer generation backend: 'bedrock' or 'extractive'."
  type        = string
  default     = "bedrock"
}

variable "embeddings_provider" {
  description = "Vector embedding backend: 'tfidf' or 'bedrock'."
  type        = string
  default     = "tfidf"
}

variable "bedrock_region" {
  description = "AWS region used for Amazon Bedrock API calls."
  type        = string
  default     = "us-east-1"
}

variable "bedrock_llm_model_id" {
  description = "Bedrock Converse model ID or inference profile."
  type        = string
  default     = "amazon.nova-lite-v1:0"
}

variable "bedrock_embed_model_id" {
  description = "Bedrock embeddings model ID."
  type        = string
  default     = "amazon.titan-embed-text-v2:0"
}

variable "upload_knowledge_base" {
  description = "Upload bundled KL University CSV datasets to S3 during apply."
  type        = bool
  default     = true
}

# ------------------------------------------------- MongoDB / DocumentDB Cloud
variable "mongodb_database_name" {
  description = "Database name inside MongoDB / Amazon DocumentDB."
  type        = string
  default     = "campus_ai"
}

variable "docdb_instance_class" {
  description = "Amazon DocumentDB (MongoDB-compatible) instance class."
  type        = string
  default     = "db.t3.medium"
}

variable "docdb_instance_count" {
  description = "Number of DocumentDB instances (2+ in prod for Multi-AZ zero-loss failover)."
  type        = number
  default     = 1
}

variable "docdb_backup_retention_days" {
  description = "Continuous point-in-time backup retention period in days (1-35)."
  type        = number
  default     = 7
}

variable "db_deletion_protection" {
  description = "Protect the MongoDB/DocumentDB cluster against accidental deletion and enforce final snapshot."
  type        = bool
  default     = true
}

variable "external_mongodb_uri" {
  description = "Optional MongoDB Atlas URI. Leave empty to provision managed Amazon DocumentDB in AWS."
  type        = string
  default     = ""
  sensitive   = true
}

# --------------------------------------------------------- Security & Cleanup
variable "certificate_arn" {
  description = "Optional ACM certificate ARN to enable HTTPS on the ALB."
  type        = string
  default     = ""
}

variable "allowed_cidrs" {
  description = "CIDRs permitted to access the ALB."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "alb_deletion_protection" {
  description = "Protect the ALB against accidental deletion in production."
  type        = bool
  default     = false
}

variable "force_destroy" {
  description = "Allow S3 bucket and ECR repo to be destroyed even when non-empty (dev only)."
  type        = bool
  default     = false
}

# --------------------------------------------------------------- Observability
variable "container_insights" {
  description = "Enable CloudWatch Container Insights on the ECS cluster."
  type        = bool
  default     = true
}

variable "log_retention_days" {
  description = "CloudWatch log retention period in days."
  type        = number
  default     = 14
}

variable "alarm_email" {
  description = "Email address for CloudWatch and AWS Budget alerts."
  type        = string
  default     = ""
}

variable "latency_alarm_seconds" {
  description = "ALB p95 latency threshold in seconds."
  type        = number
  default     = 3
}

variable "monthly_budget_usd" {
  description = "Monthly AWS Budget limit in USD (0 disables the budget resource)."
  type        = number
  default     = 0
}
