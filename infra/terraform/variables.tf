variable "aws_region" {
  description = "Region for the control plane and media buckets (India for DPDP residency)."
  type        = string
  default     = "ap-south-1"
}

variable "environment" {
  description = "Deployment environment (staging|production)."
  type        = string
  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be staging or production."
  }
}

variable "vpc_cidr" {
  description = "CIDR for the control-plane VPC."
  type        = string
  default     = "10.60.0.0/16"
}

variable "db_instance_class" {
  description = "RDS instance class for the Postgres/PostGIS control plane."
  type        = string
  default     = "db.r6g.large"
}

variable "db_allocated_storage_gb" {
  type    = number
  default = 200
}

variable "db_multi_az" {
  description = "Multi-AZ must stay true in production (single-AZ loses the control plane)."
  type        = bool
  default     = true
}

variable "media_bucket_force_destroy" {
  description = "Only ever true in ephemeral test accounts; protected by a lifecycle rule."
  type        = bool
  default     = false
}

variable "render_worker_desired_count" {
  type    = number
  default = 2
}

variable "log_retention_days" {
  type    = number
  default = 90
}
