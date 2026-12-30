###############################################################################
# Campus AI Multi-University Platform - AWS Cloud Root Module
#
#   Internet -> ALB -> ECS Fargate Tasks -> Amazon DocumentDB (MongoDB 5.0)
#                                        -> Amazon EFS (Zero-Loss Shared Disk)
#                                        -> Amazon S3  (Versioned KB & Backups)
#                                        -> Amazon Bedrock (LLM + Embeddings)
###############################################################################
locals {
  name             = "${var.project}-${var.environment}"
  task_subnets     = var.enable_nat_gateway ? module.network.private_subnet_ids : module.network.public_subnet_ids
  assign_public_ip = !var.enable_nat_gateway
  data_dir         = var.upload_knowledge_base ? abspath("${path.root}/../data/kl_university_datasets") : ""
  bedrock_models = var.llm_provider == "bedrock" || var.embeddings_provider == "bedrock" ? compact([
    var.llm_provider == "bedrock" ? var.bedrock_llm_model_id : "",
    var.embeddings_provider == "bedrock" ? var.bedrock_embed_model_id : "",
  ]) : []
}

module "network" {
  source             = "./modules/network"
  name               = local.name
  cidr_block         = var.vpc_cidr
  az_count           = var.az_count
  enable_nat_gateway = var.enable_nat_gateway
  single_nat_gateway = var.single_nat_gateway
}

module "ecr" {
  source       = "./modules/ecr"
  name         = local.name
  force_delete = var.force_destroy
}

module "storage" {
  source        = "./modules/storage"
  name          = local.name
  data_dir      = local.data_dir
  force_destroy = var.force_destroy
}

# Cloud MongoDB-compatible cluster (Amazon DocumentDB 5.0) + Secrets Manager
module "database" {
  source                 = "./modules/database"
  name                   = local.name
  vpc_id                 = module.network.vpc_id
  subnet_ids             = module.network.private_subnet_ids
  task_security_group_id = module.ecs.task_security_group_id
  database_name          = var.mongodb_database_name
  instance_class         = var.docdb_instance_class
  instance_count         = var.docdb_instance_count
  backup_retention_days  = var.docdb_backup_retention_days
  deletion_protection    = var.db_deletion_protection
  external_mongodb_uri   = var.external_mongodb_uri
}

# Persistent Multi-AZ shared storage for vector indexes & WAL mirrors
module "efs" {
  source                 = "./modules/efs"
  name                   = local.name
  vpc_id                 = module.network.vpc_id
  subnet_ids             = local.task_subnets
  task_security_group_id = module.ecs.task_security_group_id
}

module "iam" {
  source               = "./modules/iam"
  name                 = local.name
  knowledge_bucket_arn = module.storage.bucket_arn
  mongodb_secret_arn   = module.database.mongodb_secret_arn
  bedrock_model_ids    = local.bedrock_models
}

module "alb" {
  source              = "./modules/alb"
  name                = local.name
  vpc_id              = module.network.vpc_id
  vpc_cidr_block      = module.network.vpc_cidr_block
  public_subnet_ids   = module.network.public_subnet_ids
  container_port      = var.container_port
  certificate_arn     = var.certificate_arn
  allowed_cidrs       = var.allowed_cidrs
  deletion_protection = var.alb_deletion_protection
}

module "ecs" {
  source                  = "./modules/ecs"
  name                    = local.name
  environment             = var.environment
  image                   = "${module.ecr.repository_url}:${var.image_tag}"
  vpc_id                  = module.network.vpc_id
  subnet_ids              = local.task_subnets
  assign_public_ip        = local.assign_public_ip
  alb_security_group_id   = module.alb.alb_security_group_id
  target_group_arn        = module.alb.target_group_arn
  alb_arn_suffix          = module.alb.alb_arn_suffix
  target_group_arn_suffix = module.alb.target_group_arn_suffix
  execution_role_arn      = module.iam.execution_role_arn
  task_role_arn           = module.iam.task_role_arn
  container_port          = var.container_port
  cpu                     = var.task_cpu
  memory                  = var.task_memory
  desired_count           = var.min_tasks
  min_count               = var.min_tasks
  max_count               = var.max_tasks
  use_fargate_spot        = var.use_fargate_spot
  container_insights      = var.container_insights
  log_retention_days      = var.log_retention_days
  llm_provider            = var.llm_provider
  embeddings_provider     = var.embeddings_provider
  bedrock_region          = var.bedrock_region
  bedrock_llm_model_id    = var.bedrock_llm_model_id
  bedrock_embed_model_id  = var.bedrock_embed_model_id
  knowledge_s3_uri        = module.storage.knowledge_uri
  s3_backup_uri           = "s3://${module.storage.bucket_name}/backups"
  mongodb_secret_arn      = module.database.mongodb_secret_arn
  mongodb_database_name   = var.mongodb_database_name
  efs_file_system_id      = module.efs.file_system_id
  efs_access_point_id     = module.efs.access_point_id

  depends_on = [module.storage]
}

module "monitoring" {
  source                    = "./modules/monitoring"
  name                      = local.name
  environment               = var.environment
  project_tag               = var.project
  alb_arn_suffix            = module.alb.alb_arn_suffix
  target_group_arn_suffix   = module.alb.target_group_arn_suffix
  cluster_name              = module.ecs.cluster_name
  service_name              = module.ecs.service_name
  log_group_name            = module.ecs.log_group_name
  alarm_email               = var.alarm_email
  latency_threshold_seconds = var.latency_alarm_seconds
  monthly_budget_usd        = var.monthly_budget_usd
}
