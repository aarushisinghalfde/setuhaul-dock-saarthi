terraform {
  # >= 1.11: S3 native state locking (use_lockfile) is GA and write-only
  # arguments are available.
  required_version = ">= 1.11.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
  }

  # bucket and key are passed at init time:
  #   terraform init -backend-config=backend.hcl
  # (copy backend.hcl.example -> backend.hcl; bucket comes from the bootstrap output)
  backend "s3" {
    region       = "ap-south-1" # overridden by `region` in the backend config file (backend.sunlit.hcl: ap-southeast-2)
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = local.tags
  }
}
