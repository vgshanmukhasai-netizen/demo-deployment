variable "name" {
  description = "Name prefix for all network resources."
  type        = string
}

variable "cidr_block" {
  description = "VPC CIDR block."
  type        = string
  default     = "10.20.0.0/16"
}

variable "az_count" {
  description = "Number of availability zones (ALB needs at least 2)."
  type        = number
  default     = 2

  validation {
    condition     = var.az_count >= 2 && var.az_count <= 4
    error_message = "az_count must be between 2 and 4."
  }
}

variable "enable_nat_gateway" {
  description = "Create NAT gateway(s) so tasks can run in private subnets. Disable in dev to save cost (tasks then run in public subnets, still reachable only through the ALB security group)."
  type        = bool
  default     = false
}

variable "single_nat_gateway" {
  description = "Share one NAT gateway across AZs (cheaper, less resilient)."
  type        = bool
  default     = true
}
