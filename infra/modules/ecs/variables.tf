variable "name" {
  type = string
}

variable "environment" {
  type = string
}

variable "image" {
  description = "Full image URI including tag."
  type        = string
}

variable "vpc_id" {
  type = string
}

variable "subnet_ids" {
  type = list(string)
}

variable "assign_public_ip" {
  description = "Required when tasks run in public subnets (no NAT gateway)."
  type        = bool
  default     = false
}

variable "alb_security_group_id" {
  type = string
}

variable "target_group_arn" {
  type = string
}

variable "alb_arn_suffix" {
  type = string
}

variable "target_group_arn_suffix" {
  type = string
}

variable "execution_role_arn" {
  type = string
}

variable "task_role_arn" {
  type = string
}

variable "container_port" {
  type    = number
  default = 8000
}

variable "cpu" {
  type    = number
  default = 512
}

variable "memory" {
  type    = number
  default = 1024
}

variable "web_concurrency" {
  description = "Uvicorn worker processes per task."
  type        = number
  default     = 2
}

variable "desired_count" {
  type    = number
  default = 1
}

variable "min_count" {
  type    = number
  default = 1
}

variable "max_count" {
  type    = number
  default = 4
}

variable "cpu_target" {
  type    = number
  default = 60
}

variable "requests_per_target" {
  type    = number
  default = 300
}

variable "use_fargate_spot" {
  type    = bool
  default = false
}

variable "container_insights" {
  type    = bool
  default = true
}

variable "log_retention_days" {
  type    = number
  default = 14
}

variable "llm_provider" {
  type    = string
  default = "bedrock"
}

variable "embeddings_provider" {
  type    = string
  default = "tfidf"
}

variable "bedrock_region" {
  type = string
}

variable "bedrock_llm_model_id" {
  type = string
}

variable "bedrock_embed_model_id" {
  type = string
}

variable "knowledge_s3_uri" {
  type    = string
  default = ""
}

variable "s3_backup_uri" {
  description = "Versioned S3 URI for continuous MongoDB & tenant state snapshots."
  type        = string
  default     = ""
}

variable "mongodb_secret_arn" {
  description = "Secrets Manager ARN providing MONGODB_URI."
  type        = string
  default     = ""
}

variable "mongodb_database_name" {
  type    = string
  default = "campus_ai"
}

variable "efs_file_system_id" {
  type    = string
  default = ""
}

variable "efs_access_point_id" {
  type    = string
  default = ""
}

variable "metrics_namespace" {
  type    = string
  default = "CampusAI"
}

variable "extra_environment" {
  type    = map(string)
  default = {}
}
