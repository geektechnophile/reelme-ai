# Postgres/PostGIS for the control plane, with the RLS role the app must assume.

variable "name" { type = string }
variable "environment" { type = string }
variable "vpc_id" { type = string }
variable "subnet_ids" { type = list(string) }
variable "instance_class" { type = string }
variable "allocated_storage_gb" { type = number }
variable "multi_az" { type = bool }

resource "aws_db_subnet_group" "this" {
  name       = "${var.name}-db"
  subnet_ids = var.subnet_ids
}

resource "aws_security_group" "db" {
  name   = "${var.name}-db"
  vpc_id = var.vpc_id

  ingress {
    description = "Postgres from inside the VPC only"
    from_port   = 5432
    to_port     = 5432
    protocol    = "tcp"
    cidr_blocks = [data.aws_vpc.this.cidr_block]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

data "aws_vpc" "this" { id = var.vpc_id }

resource "random_password" "master" {
  length           = 40
  special          = true
  override_special = "!#$%&*()-_=+[]{}<>:?"
}

resource "aws_secretsmanager_secret" "master" {
  name       = "${var.name}-${var.environment}-db-master"
  kms_key_id = aws_kms_key.data.arn
}

resource "aws_secretsmanager_secret_version" "master" {
  secret_id     = aws_secretsmanager_secret.master.id
  secret_string = random_password.master.result
}

resource "aws_kms_key" "data" {
  description             = "${var.name} control-plane data at rest"
  enable_key_rotation     = true
  deletion_window_in_days = 30
}

resource "aws_db_instance" "this" {
  identifier                 = "${var.name}-${var.environment}"
  engine                     = "postgres"
  engine_version             = "16.4"
  instance_class             = var.instance_class
  allocated_storage        = var.allocated_storage_gb
  max_allocated_storage    = var.allocated_storage_gb * 4
  storage_encrypted        = true
  kms_key_id               = aws_kms_key.data.arn
  db_subnet_group_name     = aws_db_subnet_group.this.name
  vpc_security_group_ids   = [aws_security_group.db.id]
  multi_az                 = var.multi_az
  backup_retention_period  = 35
  deletion_protection      = true
  copy_tags_to_snapshot    = true
  auto_minor_version_upgrade = false
  performance_insights_enabled = true
  enabled_cloudwatch_logs_exports = ["postgresql", "upgrade"]

  # PostGIS is required by the geofence/RTH geometry columns in 0001_initial_schema.sql.
  parameter_group_name = aws_db_parameter_group.postgis.name
  username             = "reelme_admin"
  password             = random_password.master.result
  skip_final_snapshot  = false
  final_snapshot_identifier = "${var.name}-${var.environment}-final"
}

resource "aws_db_parameter_group" "postgis" {
  name   = "${var.name}-pg16-postgis"
  family = "postgres16"

  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
  parameter {
    name  = "log_statement"
    value = "ddl"
  }
}

output "endpoint" { value = aws_db_instance.this.endpoint }
output "master_secret_arn" { value = aws_secretsmanager_secret.master.arn }
output "kms_key_arn" { value = aws_kms_key.data.arn }
