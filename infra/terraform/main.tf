# ReelMe control plane infrastructure (misalignment #3).
#
# Everything the platform previously deployed by hand — the Postgres/PostGIS cluster, the
# tenant-isolated media bucket, the KMS keys and the ALB — is now declared here. Terraform is
# the only supported way to create production resources; the compose stack stays a local
# developer convenience.

locals {
  name = "reelme"
}

module "network" {
  source   = "./modules/network"
  name     = local.name
  vpc_cidr = var.vpc_cidr
}

module "database" {
  source              = "./modules/database"
  name                = local.name
  environment         = var.environment
  vpc_id              = module.network.vpc_id
  subnet_ids          = module.network.private_subnet_ids
  instance_class      = var.db_instance_class
  allocated_storage_gb = var.db_allocated_storage_gb
  multi_az            = var.db_multi_az
}

module "media_bucket" {
  source         = "./modules/media_bucket"
  name           = "${local.name}-${var.environment}-media"
  kms_key_arn    = module.database.kms_key_arn
  force_destroy  = var.media_bucket_force_destroy
}

# The gateway, cloud API and render workers run on ECS Fargate: no GPU host is required for
# the control plane, and the safety kernel intentionally does not run here (it lives with the
# aircraft, inside the companion process group).
resource "aws_ecs_cluster" "core" {
  name = "${local.name}-${var.environment}"

  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_cloudwatch_log_group" "service" {
  for_each          = toset(["gateway", "cloud_api", "render_worker"])
  name              = "/reelme/${var.environment}/${each.key}"
  retention_in_days = var.log_retention_days
  kms_key_id        = module.database.kms_key_arn
}

resource "aws_security_group" "service" {
  name        = "${local.name}-${var.environment}-services"
  description = "Gateway/cloud-api/render-worker egress to RDS and S3 only"
  vpc_id      = module.network.vpc_id

  egress {
    description = "HTTPS to AWS APIs (S3, KMS, Secrets Manager)"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    description = "Postgres"
    from_port   = 5432
    to_port     = 5432
    protocol    = "tcp"
    cidr_blocks = ["10.60.0.0/16"]
  }
}

resource "aws_iam_role" "task" {
  name = "${local.name}-${var.environment}-task"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "task" {
  role = aws_iam_role.task.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket"
        ]
        Resource = [
          module.media_bucket.bucket_arn,
          "${module.media_bucket.bucket_arn}/*"
        ]
      },
      {
        Effect   = "Allow"
        Action   = ["kms:Encrypt", "kms:Decrypt", "kms:GenerateDataKey"]
        Resource = [module.database.kms_key_arn]
      },
      {
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = [module.database.master_secret_arn]
      }
    ]
  })
}
