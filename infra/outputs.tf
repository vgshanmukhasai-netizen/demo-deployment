output "application_url" {
  description = "Public URL of the Campus AI Multi-University Platform."
  value       = module.alb.url
}

output "alb_dns_name" {
  description = "DNS name of the Application Load Balancer."
  value       = module.alb.alb_dns_name
}

output "ecr_repository_url" {
  description = "Amazon ECR repository URL for pushing Docker images."
  value       = module.ecr.repository_url
}

output "ecs_cluster_name" {
  description = "ECS Fargate cluster name."
  value       = module.ecs.cluster_name
}

output "ecs_service_name" {
  description = "ECS Fargate service name."
  value       = module.ecs.service_name
}

output "knowledge_bucket_name" {
  description = "Versioned S3 bucket storing institutional knowledge bases and zero-loss database snapshots."
  value       = module.storage.bucket_name
}

output "knowledge_s3_uri" {
  description = "S3 URI mounted into the Campus AI synchronization service."
  value       = module.storage.knowledge_uri
}

output "mongodb_cluster_identifier" {
  description = "Managed AWS DocumentDB (MongoDB 5.0) cluster identifier."
  value       = module.database.cluster_identifier
}

output "mongodb_endpoint" {
  description = "Private VPC endpoint for the managed MongoDB / DocumentDB cluster."
  value       = module.database.endpoint
}

output "mongodb_secret_arn" {
  description = "AWS Secrets Manager ARN holding the encrypted MONGODB_URI."
  value       = module.database.mongodb_secret_arn
}

output "efs_file_system_id" {
  description = "Encrypted Multi-AZ Amazon EFS filesystem ID backing persistent container storage."
  value       = module.efs.file_system_id
}

output "cloudwatch_dashboard_url" {
  description = "URL to the CloudWatch monitoring dashboard."
  value       = module.monitoring.dashboard_url
}
