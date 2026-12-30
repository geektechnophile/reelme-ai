terraform {
  required_version = ">= 1.7.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.60"
    }
  }

  # Remote state is mandatory for a regulated platform: local state cannot be audited,
  # locked or shared between the two operators who run a deployment.
  backend "s3" {
    bucket         = "reelme-terraform-state"
    key            = "prod/terraform.tfstate"
    region         = "ap-south-1"
    encrypt        = true
    dynamodb_table = "reelme-terraform-locks"
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "reelme"
      Environment = var.environment
      ManagedBy   = "terraform"
      Compliance  = "DPDP-2023"
    }
  }
}
